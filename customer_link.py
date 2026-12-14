"""A customer Excel (or CSV) file on this computer that the customer list follows.

You pick the file and its sheets once. From then on, every time you press Save in Excel, the groups that come from
that file are updated to match it (other groups are left alone). The link is kept in customer_link.json.
Safety: if a save would drop more than half of the linked customers at once, nothing is changed until you press
"Read it now" (an accidental delete in Excel does not wipe your list)."""
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

import customers
import extract_emails
import mailer

HERE = Path(__file__).resolve().parent
LINK_FILE = HERE / "customer_link.json"
CHECK_EVERY = 5          # seconds between looks at the file
SETTLE = 2               # wait until the file has not changed for this long (Excel saves in steps)
MISSING_GRACE = 30       # a file can vanish for a moment while Excel or OneDrive saves it
MAX_BYTES = 25 * 1024 * 1024
BIG_DROP = 0.5           # hold a save that leaves fewer than half of the linked customers
LOCK = threading.RLock()  # one change to the customer list at a time
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

_state = {"seen": None, "missing_since": None, "error": "", "held": "", "read_at": "", "file_saved": "",
          "customers": 0, "unused": [], "gone": [], "dirty": False}


def load():
    """The link, or None: {"path", "choices": [{"sheet", "group", "on"}], "add_dnd", "groups": [...]}."""
    try:
        d = json.loads(LINK_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) and d.get("path") and isinstance(d.get("choices"), list) else None


def _save(link):
    tmp = LINK_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(link, indent=2), encoding="utf-8")
    extract_emails.swap_in(tmp, LINK_FILE)


def check_path(text):
    """The file named in text, made absolute and checked. Raises mailer.UserError."""
    raw = (text or "").strip().strip('"').strip()
    if not raw:
        raise mailer.UserError("Choose your customer Excel file, or paste where it is saved.")
    p = Path(os.path.expandvars(raw)).expanduser()
    if not p.is_absolute():
        raise mailer.UserError('Paste the whole path, like C:\\Users\\you\\OneDrive\\Customers.xlsx '
                               '(in File Explorer: hold Shift, right-click the file, "Copy as path").')
    if p.suffix.lower() not in (".xlsx", ".xlsm", ".csv"):
        raise mailer.UserError("Link an Excel workbook (.xlsx) or a CSV file. For an old .xls file, open it in Excel "
                               "and choose File > Save As > Excel Workbook (.xlsx).")
    if not p.is_file():
        raise mailer.UserError(f"There is no file at {p}. Check the path, or use Choose the file.")
    return p


def _open_shared(p):
    """Open for reading while Excel has the file open. Excel lets others read it only if they also allow it to be
    renamed or deleted (FILE_SHARE_DELETE), which Python's own open() does not ask for."""
    if os.name != "nt":
        return open(p, "rb")
    import ctypes
    import msvcrt
    from ctypes import wintypes
    create = ctypes.windll.kernel32.CreateFileW
    create.restype = wintypes.HANDLE
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
                       wintypes.DWORD, wintypes.HANDLE]
    GENERIC_READ, SHARE_ALL, OPEN_EXISTING, NORMAL = 0x80000000, 0x1 | 0x2 | 0x4, 3, 0x80
    handle = create(str(p), GENERIC_READ, SHARE_ALL, None, OPEN_EXISTING, NORMAL, None)
    if handle is None or handle == ctypes.c_void_p(-1).value:
        err = ctypes.GetLastError()
        if err in (2, 3):
            raise FileNotFoundError(str(p))
        raise PermissionError(err, "cannot open", str(p))
    return os.fdopen(msvcrt.open_osfhandle(handle, os.O_RDONLY | getattr(os, "O_BINARY", 0)), "rb")


def read_bytes(p):
    """The file's bytes. Raises mailer.UserError (too big, or cannot be opened right now)."""
    size = p.stat().st_size
    if size > MAX_BYTES:
        raise mailer.UserError(f"{p.name} is too big (over 25 MB).")
    try:
        with _open_shared(p) as f:
            return f.read()
    except FileNotFoundError:
        raise _Busy(f"{p.name} is being saved. It is tried again in a few seconds.") from None
    except PermissionError:
        raise _Busy(f"{p.name} cannot be opened right now (Excel or OneDrive may be saving it). "
                    "It is tried again in a few seconds.") from None


def read_file(p):
    """The customer summary of the file (as for an upload). Raises mailer.UserError."""
    try:
        return customers.read_file(p.name, read_bytes(p))
    except customers.ListError as e:
        raise mailer.UserError(str(e)) from None


def owned_groups(choices):
    out = []
    for c in choices:
        if c.get("on") is True:
            try:
                g = customers.clean_group(c.get("group") or c.get("sheet") or "")
            except customers.ListError:
                continue
            if g.casefold() not in {x.casefold() for x in out}:
                out.append(g)
    return out


def _group_of(choice):
    g = owned_groups([choice])
    return g[0] if g else ""


def is_linked_group(group):
    link = load()
    return bool(link) and group.casefold() in {g.casefold() for g in link.get("groups", [])}


def _stamp(p):
    st = p.stat()
    return (st.st_mtime_ns, st.st_size)


def _apply(link, summary, force, also_replace=()):
    """Put the file's ticked sheets in place of the linked groups. Returns a result dict or raises UserError."""
    try:
        records, dnd = customers.records_from(summary, link["choices"])
    except customers.ListError:
        names = ", ".join(f'"{c["sheet"]}"' for c in link["choices"] if c.get("on") is True)
        raise mailer.UserError(f"The linked sheets ({names}) are no longer in the file, or have no email "
                               "addresses. Nothing was changed. Use Change sheets to pick them again.") from None
    owned = {g.casefold() for g in link["groups"]} | {g.casefold() for g in also_replace}
    try:
        current = customers.load_current()
    except customers.ListError as e:  # not read: going on would lose the groups that are not linked
        raise _Busy(str(e)) from None
    before = len({r["email"] for r in current if r["group"].casefold() in owned})
    after = len({r["email"] for r in records})
    if not force and before >= 20 and after < before * BIG_DROP:
        raise _Held(f"The file now has {after:,} customers in the linked groups instead of {before:,}, so nothing was "
                    "changed (in case rows were deleted by mistake). If that is right, press Read it now.")
    kept = [r for r in current if r["group"].casefold() not in owned]
    final = customers.merge(kept, records)
    key = lambda rows: sorted(tuple(r.get(k) or "" for k in customers.FIELDS) for r in rows)  # noqa: E731
    if key(final) == key(current):
        result = customers.summarize(final)  # nothing changed in the linked sheets: no new backup
    else:
        try:
            result = customers.write_list(final)
        except customers.ListError as e:  # usually the list is open in Excel: tried again at the next check
            raise _Busy(str(e)) from None
    added_dnd = []
    if link.get("add_dnd") and dnd:
        added_dnd, _ = mailer.add_unsubscribes(" ".join(sorted(dnd)), note=f"Marked DND in {Path(link['path']).name}")
    return {**result, "linked_customers": after, "dnd_added": len(added_dnd)}


class _Held(mailer.UserError):
    """A save that would drop many customers at once: waits for "Read it now"."""


class _Busy(mailer.UserError):
    """The file is locked for a moment: tried again at the next check."""


def sync(force=False, also_replace=()):
    """Read the linked file now and update the linked groups. Returns the result, or raises mailer.UserError.
    force: also when the file looks unchanged, and even if it drops many customers at once."""
    with LOCK:
        link = load()
        if not link:
            raise mailer.UserError("No customer Excel file is linked.")
        p = Path(link["path"])
        try:
            stamp = _stamp(p)
        except OSError:
            raise mailer.UserError(f"{p.name} is not at {p.parent} any more. If you moved or renamed it, "
                                   "link it again.") from None
        try:
            summary = read_file(p)
            result = _apply(link, summary, force, also_replace)
        except _Held as e:
            _state.update(seen=stamp, held=str(e), error="")
            raise
        except _Busy as e:
            _state.update(error=str(e), held="", dirty=True)  # try again at the next check
            raise
        except mailer.UserError as e:
            _state.update(seen=stamp, error=str(e), held="")  # tried again once the file is saved again
            raise
        ticked = {c["sheet"] for c in link["choices"] if c.get("on") is True}
        in_file = {s["sheet"] for s in summary["sheets"]}
        _state.update(seen=stamp, missing_since=None, error="", held="", dirty=False,
                      gone=sorted(ticked - in_file),
                      read_at=datetime.now().strftime("%Y-%m-%d %H:%M"),
                      file_saved=datetime.fromtimestamp(stamp[0] / 1e9).strftime("%Y-%m-%d %H:%M"),
                      customers=result["linked_customers"],
                      unused=[s["sheet"] for s in summary["sheets"] if s["sheet"] not in ticked])
        return result


def link_file(path, choices, add_dnd):
    """Start following the file with these sheet choices (replacing any earlier link), and read it now."""
    p = check_path(path)
    clean = [{"sheet": str(c.get("sheet") or ""), "group": str(c.get("group") or "").strip(), "on": c.get("on") is True}
             for c in choices if isinstance(c, dict)]
    groups = owned_groups(clean)
    if not groups:
        raise mailer.UserError("Tick at least one sheet to link.")
    with LOCK:
        old = load()
        # a linked sheet whose group was renamed: its customers move to the new name. A sheet that is no longer
        # ticked keeps its group as it is (it just stops following the file).
        same_file = bool(old) and Path(old["path"]) == p
        before = {c["sheet"]: c for c in old["choices"] if c.get("on") is True} if same_file else {}
        renamed = []
        for c in clean:
            was = _group_of(before[c["sheet"]]) if c["on"] and c["sheet"] in before else ""
            if was and was.casefold() != _group_of(c).casefold():
                renamed.append(was)
        _save({"path": str(p), "choices": clean, "add_dnd": add_dnd is True, "groups": groups,
               "linked": datetime.now().isoformat(timespec="seconds")})
        _state.update(seen=None, error="", held="")
        try:
            return sync(force=True, also_replace=renamed)
        except Exception:  # the file could not be used: keep the earlier link (or none)
            if old:
                _save(old)
            else:
                LINK_FILE.unlink(missing_ok=True)
            raise


def unlink():
    """Stop following the file. The customers stay on the list as they are."""
    with LOCK:
        LINK_FILE.unlink(missing_ok=True)
        _state.update(seen=None, error="", held="", read_at="", file_saved="", customers=0, unused=[], gone=[])


def mark_dirty():
    """The list was changed by hand: the next check puts the linked groups back as the file has them."""
    _state["dirty"] = True


def status():
    link = load()
    if not link:
        return None
    p = Path(link["path"])
    return {"path": str(p), "name": p.name, "folder": str(p.parent), "groups": link.get("groups", []),
            "sheets": [c["sheet"] for c in link["choices"] if c.get("on") is True], "add_dnd": bool(link.get("add_dnd")),
            "read_at": _state["read_at"], "file_saved": _state["file_saved"], "customers": _state["customers"],
            "error": _state["error"], "held": _state["held"], "unused": _state["unused"], "gone": _state["gone"]}


def check_once():
    """Called every few seconds: read the file again if it was saved since the last read."""
    link = load()
    if not link:
        return
    p = Path(link["path"])
    try:
        stamp = _stamp(p)
    except OSError:
        now = time.time()
        if _state["missing_since"] is None:
            _state["missing_since"] = now
        elif now - _state["missing_since"] > MISSING_GRACE:
            _state["error"] = (f"{p.name} is not at {p.parent} any more. If you moved or renamed it, link it again. "
                               "Your customer list is unchanged.")
        return
    _state["missing_since"] = None
    if stamp == _state["seen"] and not _state["dirty"]:
        return
    if time.time() - stamp[0] / 1e9 < SETTLE:
        return  # still being saved: look again next time
    try:
        sync(force=False)
    except mailer.UserError:
        pass  # kept in the status for the Customer list page; a held save waits for "Read it now"


def watch_loop():
    try:
        if load():
            _state["dirty"] = True  # the file may have changed while Carrier Mailer was closed
    except Exception:
        pass
    while True:
        try:
            check_once()
        except Exception:
            import traceback
            traceback.print_exc()
        time.sleep(CHECK_EVERY)


DIALOG = r"""
import os, sys, tkinter
from tkinter import filedialog
root = tkinter.Tk()
root.withdraw()
root.attributes("-topmost", True)
start = os.environ.get("OneDrive") or os.path.join(os.path.expanduser("~"), "Documents")
path = filedialog.askopenfilename(parent=root, title="Choose your customer Excel file", initialdir=start,
                                  filetypes=[("Excel or CSV", "*.xlsx *.xlsm *.csv"), ("All files", "*.*")])
sys.stdout.write(path or "")
"""


def choose_file():
    """Show the Windows "Open" window on this computer and return the chosen path ("" if cancelled)."""
    try:
        r = subprocess.run([sys.executable, "-c", DIALOG], capture_output=True, text=True, timeout=600,
                           creationflags=NO_WINDOW)
    except (OSError, subprocess.TimeoutExpired):
        raise mailer.UserError("Could not open the file window. Paste the file's path instead.") from None
    if r.returncode != 0:
        raise mailer.UserError("Could not open the file window. Paste the file's path instead.")
    return os.path.normpath(r.stdout.strip()) if r.stdout.strip() else ""
