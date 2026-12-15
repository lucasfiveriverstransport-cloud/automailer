"""Carrier Mailer as a desktop app: its own window, and no black window to keep open.

Started by the Carrier Mailer icon on the desktop ("Make Desktop Icon.bat" puts it there). It runs the same program
as web_app.py, and shows the same page in a Microsoft Edge (or Chrome) window that has no tabs or address bar.
Closing that window closes the program. If emails are still going out, it first asks whether to keep sending.
"""
import ctypes
import http.client
import os
import subprocess
import sys
import threading
import time
import uuid
import webbrowser
from ctypes import wintypes
from pathlib import Path

if sys.stdout is None or sys.stderr is None:  # started without a black window: there is nowhere to print to
    sys.stdout = sys.stderr = open(os.devnull, "w", encoding="utf-8")  # noqa: SIM115

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
PYTHON = Path(sys.executable).with_name("pythonw.exe")  # the Python that opens no black window
TITLE = "Carrier Mailer"
ICON = HERE / "carrier_mailer.ico"
PROFILE = HERE / "app_window"     # the window's own browser profile: its size, and what the page remembers
OPEN_WAIT = 20                    # seconds the window may take to appear
BROWSERS = [(var, rest) for rest in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe")
            for var in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA")]

user32 = ctypes.WinDLL("user32", use_last_error=True)
user32.MessageBoxW.argtypes = [wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.UINT]
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateMutexW.argtypes, kernel32.CreateMutexW.restype = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR], wintypes.HANDLE
kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
kernel32.ReleaseMutex.argtypes = kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
user32.EnumWindows.argtypes = [_ENUM, wintypes.LPARAM]


# ------------------------------------------------------------------ messages
def tell(text, problem=False):
    user32.MessageBoxW(None, text, TITLE, (0x10 if problem else 0x40) | 0x50000)  # in front of other windows


def ask(text):
    """A Yes/No question. True for Yes."""
    return user32.MessageBoxW(None, text, TITLE, 0x4 | 0x20 | 0x50000) == 6


# ------------------------------------------------------------------ the window
def find_browser():
    for var, rest in BROWSERS:
        exe = Path(os.environ.get(var) or "?") / rest
        if exe.is_file():
            return exe
    return None


def window_open():
    """True while the app window is open. The browser holds this file for as long as it uses the profile; one left
    behind by a power cut is held by nobody, so it can be removed."""
    try:
        (PROFILE / "lockfile").unlink()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return False


def find_window():
    """The app window's handle, or None. An ordinary browser window also has the browser's name in its title."""
    found = []

    def look(hwnd, _):
        cls, title = ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(300)
        user32.GetClassNameW(hwnd, cls, 64)
        user32.GetWindowTextW(hwnd, title, 300)
        if cls.value == "Chrome_WidgetWin_1" and title.value.endswith(TITLE) and user32.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True

    user32.EnumWindows(_ENUM(look), 0)
    return found[0] if found else None


class _Guid(ctypes.Structure):
    _fields_ = [("raw", ctypes.c_ubyte * 16)]

    def __init__(self, text):
        super().__init__((ctypes.c_ubyte * 16)(*uuid.UUID(text).bytes_le))


class _Key(ctypes.Structure):
    _fields_ = [("group", _Guid), ("number", wintypes.DWORD)]


class _Text(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_ushort), ("_", ctypes.c_ushort * 3), ("text", ctypes.c_wchar_p), ("_2", ctypes.c_void_p)]


def own_taskbar_button(hwnd):
    """Give the window its own taskbar button and icon. Pinned to the taskbar, it then starts Carrier Mailer;
    without this the pin would only open the browser."""
    store = ctypes.c_void_p()
    ctypes.OleDLL("ole32").CoInitialize(None)
    get_store = ctypes.OleDLL("shell32").SHGetPropertyStoreForWindow
    get_store.argtypes = [wintypes.HWND, ctypes.c_void_p, ctypes.c_void_p]
    get_store(hwnd, ctypes.byref(_Guid("886d8eeb-8cf2-4446-8d02-cdba1dbdcf99")), ctypes.byref(store))  # IPropertyStore
    calls = ctypes.cast(ctypes.cast(store, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    release = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(calls[2])
    set_value = ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(calls[6])
    group = _Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3")  # System.AppUserModel
    try:
        for number, text in ((2, f'"{PYTHON}" "{Path(__file__).resolve()}"'), (4, TITLE), (3, str(ICON)), (5, "CarrierMailer.App")):
            set_value(store, ctypes.byref(_Key(group, number)), ctypes.byref(_Text(31, text=text)))
    finally:
        release(store)


def wait_for(look, seconds):
    end = time.monotonic() + seconds
    while not (got := look()) and time.monotonic() < end:
        time.sleep(0.1)
    return got


def show_window(url):
    """Bring the app window to the front, or open it. False when no browser could open one."""
    turn = kernel32.CreateMutexW(None, False, "CarrierMailer.window." + url.rsplit(":", 1)[-1])
    kernel32.WaitForSingleObject(turn, (OPEN_WAIT + 10) * 1000)  # the icon was clicked twice: one window is enough
    try:
        return _show_window(url)
    finally:
        kernel32.ReleaseMutex(turn)
        kernel32.CloseHandle(turn)


def _show_window(url):
    hwnd = wait_for(find_window, 5) if window_open() else None
    if hwnd:
        if user32.IsIconic(wintypes.HWND(hwnd)):
            user32.ShowWindow(wintypes.HWND(hwnd), 9)  # it was minimized
        user32.SetForegroundWindow(wintypes.HWND(hwnd))
        return True
    exe = find_browser()
    if not exe:
        return False
    args = [str(exe), f"--app={url}", f"--user-data-dir={PROFILE}", "--no-first-run", "--no-default-browser-check",
            "--disable-background-mode", "--disable-sync", "--hide-crash-restore-bubble"]
    if not PROFILE.exists():  # after the first time it opens as you left it
        args.append("--window-size=1320,900")
    try:
        subprocess.Popen(args, close_fds=True)
    except OSError:
        return False
    if not wait_for(window_open, OPEN_WAIT):
        return False
    hwnd = wait_for(find_window, OPEN_WAIT)
    if hwnd:
        try:
            own_taskbar_button(hwnd)
        except OSError:
            pass  # only the taskbar button: not a reason to stop
    return True


# ------------------------------------------------------------------ running and closing
def is_carrier_mailer(port):
    """Is it Carrier Mailer that answers on this port?"""
    try:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
        conn.request("GET", "/", headers={"Host": f"localhost:{port}"})
        return (conn.getresponse().getheader("Server") or "").startswith("CarrierMailer")
    except (OSError, http.client.HTTPException):
        return False


def sending(web_app):
    """The sends that are still sending (not paused, not being stopped)."""
    with web_app.App.lock:
        return [dict(j) for j in web_app.App.jobs.values() if j["running"] and not j["paused"] and not j["stop"].is_set()]


def progress(jobs):
    return "\n".join(f"{j['lane'].capitalize()}: {j['sent'] + j['failed']:,} of {j['total']:,} done" for j in jobs)


def result(web_app, lanes):
    """What came of the sends that went on after the window was closed."""
    out = []
    with web_app.App.lock:
        jobs = [dict(web_app.App.jobs[lane]) for lane in lanes if lane in web_app.App.jobs]
    for j in jobs:
        line = f"{j['lane'].capitalize()}: {j['sent']:,} sent" + (f", {j['failed']:,} failed" if j["failed"] else "")
        out.append(line + f". {j['error'] or j['message']}")
    return "\n".join(out)


def stay_until_closed(web_app):
    """Return when Carrier Mailer may close: the window is closed, and no send has to go on without it."""
    background = []  # the sends you chose to keep going with the window closed
    while True:
        time.sleep(0.5)
        if window_open():
            background = []
            continue
        active = sending(web_app)
        if active and not background:
            keep = ask(f"Emails are still going out.\n\n{progress(active)}\n\nKeep sending with the window closed?\n\n"
                       "Yes: it goes on, and a message tells you when it is done.\n"
                       "No: it stops here. Next time, press Continue sending for the rest.")
            if window_open():
                continue  # opened again meanwhile: carry on as normal
            if not keep:
                return
            background = [j["lane"] for j in active]
        elif not active:
            if background:
                tell("Sending has ended.\n\n" + result(web_app, background))
                background = []
                if window_open():
                    continue
            return


def claim(web_app, seconds=0):
    """Take this program's place on the computer, trying for a while. None when it stays taken."""
    end = time.monotonic() + seconds
    while True:
        try:
            return web_app.open_server()
        except OSError:
            if time.monotonic() >= end:
                return None
        time.sleep(0.25)


def run():
    import web_app
    url = f"http://localhost:{web_app.PORT}"
    server = claim(web_app)
    if not server and not is_carrier_mailer(web_app.PORT):  # perhaps Carrier Mailer, just closing
        server = claim(web_app, 5)
        if not server and not is_carrier_mailer(web_app.PORT):
            return tell("Carrier Mailer cannot start: another program is using its place "
                        f"(port {web_app.PORT}) on this computer. Restart the computer and try again.", problem=True)
    if not server:  # it is running already: just show its window
        if not show_window(url):
            webbrowser.open(url)
        server = claim(web_app, 5)  # unless it was just closing: then start it again
        if not server:
            return None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    web_app.start_background()
    if not show_window(url):
        webbrowser.open(url)
        tell("Carrier Mailer is open in your browser.\n\nLeave this message open while you use it. "
             "Press OK to close Carrier Mailer.")
    stay_until_closed(web_app)
    web_app.stop_for_closing()
    server.shutdown()
    server.server_close()
    return None


# ------------------------------------------------------------------ the desktop icon
def make_icon(folder=None):
    """Put the Carrier Mailer icon on the desktop (or in folder). Returns the path of the icon."""
    script = ("$d = if ($env:CM_FOLDER) { $env:CM_FOLDER } else { [Environment]::GetFolderPath('Desktop') }; "
              "$p = Join-Path $d 'Carrier Mailer.lnk'; $s = (New-Object -ComObject WScript.Shell).CreateShortcut($p); "
              "$s.TargetPath = $env:CM_PYTHON; $s.Arguments = '\"' + $env:CM_APP + '\"'; $s.WorkingDirectory = $env:CM_HERE; "
              "$s.IconLocation = $env:CM_ICON; $s.Description = 'Carrier Mailer'; $s.Save(); "
              "[Console]::OutputEncoding = [Text.Encoding]::UTF8; Write-Output $p")
    env = {**os.environ, "CM_FOLDER": str(folder or ""), "CM_PYTHON": str(PYTHON), "CM_APP": str(Path(__file__).resolve()),
           "CM_HERE": str(HERE), "CM_ICON": str(ICON)}
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], env=env, capture_output=True,
                       text=True, encoding="utf-8", timeout=60)
    if r.returncode or not r.stdout.strip():
        raise RuntimeError(r.stderr.strip() or "Windows did not make the icon.")
    return r.stdout.strip()


def main():
    if "--make-icon" in sys.argv:
        print(f"Done: {make_icon()}")
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text in the messages
    except (AttributeError, OSError):
        pass
    try:
        run()
    except Exception as e:
        try:
            import web_app
            web_app.log_error("desktop app")
        except Exception:
            pass
        tell(f"Carrier Mailer had a problem and has to close: {e}\n\nOpen it again from its icon. If this comes back, "
             'start it with "Start Carrier Mailer.bat" and take a screenshot of the black window.', problem=True)


if __name__ == "__main__":
    main()
