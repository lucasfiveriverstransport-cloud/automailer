"""Packs Carrier Mailer into one zip file to move it to another Windows PC (for example a Windows 365 Cloud PC):
the program, your carrier and customer lists, templates, signature, settings, send history, backups and any
unfinished send. Double-click "Pack for a new PC.bat" to run it.

Not included, on purpose:
- your Outlook / Google sign-in (it stays on this PC): sign in again on the new PC, under Settings;
- the link to your customer Excel file (its path is different there): link it again, under Customer list;
- frontend/node_modules (only needed to rebuild the screen; "npm install" brings it back).
"""
import http.client
import json
import re
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE.parent / "Carrier Mailer for new PC.zip"
PORT = 8765
SKIP_PATHS = ("frontend/node_modules/", "frontend/dist/")
SKIP_DIRS = {"__pycache__", ".pytest_cache"}
SKIP_FILES = {"customer_link.json", "customer_link.tmp", OUT.name}


def running_sends():
    """Names of sends that are going out right now on this PC (paused ones do not count). [] if it is closed."""
    def get(path, token=None):
        c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
        headers = {"Host": f"127.0.0.1:{PORT}"}
        if token:
            headers["X-Api-Token"] = token
        c.request("GET", path, headers=headers)
        return c.getresponse().read().decode("utf-8")
    try:
        token = re.search(r'name="api-token" content="([^"]+)"', get("/")).group(1)
        jobs = json.loads(get("/api/job", token)).get("jobs", {})
    except (OSError, AttributeError, ValueError):
        return []
    return [j.get("campaign") or lane for lane, j in jobs.items() if j.get("running") and not j.get("paused")]


def wanted(rel):
    parts = rel.split("/")
    return not (rel.startswith(SKIP_PATHS) or SKIP_DIRS.intersection(parts[:-1]) or parts[-1] in SKIP_FILES)


def main():
    out = Path(sys.argv[sys.argv.index("--out") + 1]) if "--out" in sys.argv else OUT
    busy = running_sends()
    if busy:
        print("A send is going out right now: " + ", ".join(busy))
        print("Press Pause on it (or wait until it finishes), then run this again.")
        return 1
    files = sorted(p for p in HERE.rglob("*") if p.is_file() and wanted(p.relative_to(HERE).as_posix()))
    tmp = out.with_name(out.name + ".part")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, "Carrier Mailer/" + p.relative_to(HERE).as_posix())
    tmp.replace(out)
    print(f"Packed {len(files)} files into:\n  {out}  ({out.stat().st_size / 1e6:.1f} MB)\n")
    if (HERE / "unfinished_sends").is_dir() and any((HERE / "unfinished_sends").rglob("send.json")):
        print("It includes your unfinished send. After the move, continue it on the new PC only.\n")
    print("Next, on the new PC:")
    print('  1. Copy the zip there and unzip it (right-click > Extract All).')
    print('  2. Install Python from python.org (tick "Add python.exe to PATH").')
    print('  3. Double-click "Start Carrier Mailer.bat" in the unzipped "Carrier Mailer" folder.')
    print("  4. Settings: sign in to your mailbox. Customer list: link your Excel file again.")
    print("Then close Carrier Mailer on this PC and use only the new one, so no email goes out twice.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
