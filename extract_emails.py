"""Extract carrier emails from the carrier list workbook.

Layout of the workbook: one sheet per port, one column per service type
(Legal Weight, Overweight, Hazmat, ...), one email per cell.

Usage:
    python extract_emails.py "D:\\Carrier List (updated).xlsx"

Writes, next to this script:
    carrier_emails.csv   one row per (port, service, email)  -> used for sending
    emails_by_port.csv   one row per port with all its unique emails
Only the Python standard library is used.
"""
import csv
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

DEFAULT_INPUT = r"D:\Carrier List (updated).xlsx"
OUT_DIR = Path(__file__).resolve().parent

SKIP_SHEETS = {"Sheet1"}  # a rate quote, not a carrier list
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
NAMED_RE = re.compile(r'"?([^"<>,;]+?)"?\s*<\s*([^<>\s]+@[^<>\s]+)\s*>')

NS = {
    "m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
    "pr": "http://schemas.openxmlformats.org/package/2006/relationships",
}


# ---------------------------------------------------------------- xlsx reader
def _col_index(ref):
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + (ord(ch) - 64)
    return n - 1


def _text(el):
    return "".join(t.text or "" for t in el.iter(f"{{{NS['m']}}}t"))


def read_workbook(path):
    """Return {sheet_name: [[cell, ...], ...]} with every value as a string."""
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            shared = [_text(si) for si in root.findall("m:si", NS)]
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
        rel_map = {r.get("Id"): r.get("Target") for r in rels.findall("pr:Relationship", NS)}

        sheets = {}
        for s in wb.find("m:sheets", NS).findall("m:sheet", NS):
            target = rel_map[s.get(f"{{{NS['r']}}}id")].lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            root = ET.fromstring(z.read(target))
            rows = []
            for row in root.iter(f"{{{NS['m']}}}row"):
                cells = {}
                for c in row.findall("m:c", NS):
                    t, v = c.get("t"), c.find("m:v", NS)
                    if t == "s" and v is not None:
                        val = shared[int(v.text)]
                    elif t == "inlineStr":
                        val = _text(c)
                    else:
                        val = v.text if v is not None and v.text else ""
                    cells[_col_index(c.get("r"))] = val.strip()
                rows.append([cells.get(i, "") for i in range(max(cells) + 1)] if cells else [])
            sheets[s.get("name")] = rows
        return sheets


# ---------------------------------------------------------------- extraction
def clean_port(name):
    name = re.sub(r"\s+", " ", name).strip()
    return re.sub(r"\s+,", ",", name)


def parse_cell(cell):
    """Return [(email, display_name)] found in one cell."""
    names = {e.lower(): n.strip() for n, e in NAMED_RE.findall(cell)}
    out, seen = [], set()
    for e in EMAIL_RE.findall(cell):
        e = e.strip(".'").lower()
        if e not in seen:
            seen.add(e)
            name = names.get(e, "")
            out.append((e, "" if "@" in name else name))
    return out


def extract(path):
    records = []  # dicts: port, service, email, name
    for sheet, rows in read_workbook(path).items():
        if sheet in SKIP_SHEETS:
            continue
        rows = [r for r in rows if any(r)]
        if not rows:
            continue
        port = clean_port(sheet)
        header = rows[0]
        width = max(len(r) for r in rows)
        services, data_rows = [], rows[1:]
        for i in range(width):
            h = header[i] if i < len(header) else ""
            if "@" in h:
                # Houston, TX: the Legal Weight emails were pasted into the header cell
                services.append("Legal Weight" if i == 0 else "Unlabeled")
            elif h.lower() == "emails" or not h:
                services.append("General")
            else:
                services.append(re.sub(r"\s+", " ", h).strip())
        if any("@" in h for h in header):
            data_rows = rows  # header cell itself contains emails
        seen = set()
        for r in data_rows:
            for i, cell in enumerate(r):
                if "@" not in cell:
                    continue
                for email, name in parse_cell(cell):
                    key = (services[i], email)
                    if key not in seen:
                        seen.add(key)
                        records.append({"port": port, "service": services[i], "email": email, "name": name})
    return records


LONG_CSV = OUT_DIR / "carrier_emails.csv"
PORT_CSV = OUT_DIR / "emails_by_port.csv"


def write_lists(records):
    """(Re)write carrier_emails.csv and emails_by_port.csv from rows with port, service, email, name.
    Raises PermissionError when one of them is open in Excel."""
    by_port = defaultdict(dict)  # port -> {email: None} (ordered set)
    for r in records:
        by_port[r["port"]][r["email"]] = None
    tmp_long, tmp_port = LONG_CSV.with_suffix(".tmp"), PORT_CSV.with_suffix(".tmp")
    try:
        with tmp_long.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=["port", "service", "email", "name"], extrasaction="ignore")
            w.writeheader()
            w.writerows(records)
        with tmp_port.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["port", "unique_emails", "emails"])
            for port in sorted(by_port):
                emails = list(by_port[port])
                w.writerow([port, len(emails), "; ".join(emails)])
        tmp_long.replace(LONG_CSV)  # swap in only after both files were written completely
        tmp_port.replace(PORT_CSV)
    finally:
        tmp_long.unlink(missing_ok=True)
        tmp_port.unlink(missing_ok=True)
    return by_port


def rebuild(src, exclude=()):
    """Read the workbook and (re)write both CSV files. Returns a summary dict.
    exclude: addresses to leave out (ones that failed or bounced before); the rows left out
    are returned as summary["excluded_rows"].
    Raises ValueError with a readable message if the file is not a usable carrier list;
    in that case the existing CSV files are left untouched."""
    try:
        records = extract(Path(src))
    except (zipfile.BadZipFile, KeyError, ET.ParseError, OSError) as e:
        raise ValueError(f"Could not read that file as an Excel workbook (.xlsx): {e}") from None
    if not records:
        raise ValueError("No email addresses were found in that workbook.")
    exclude = {e.lower() for e in exclude}
    left_out = [r for r in records if r["email"] in exclude]
    records = [r for r in records if r["email"] not in exclude]
    if not records:
        raise ValueError("Every address in that workbook failed or bounced before.")

    try:
        by_port = write_lists(records)
    except PermissionError:
        raise ValueError("Close carrier_emails.csv and emails_by_port.csv in Excel, then try again.") from None

    services = defaultdict(int)
    for r in records:
        services[r["service"]] += 1
    return {
        "ports": len(by_port),
        "rows": len(records),
        "unique_emails": len({r["email"] for r in records}),
        "services": dict(sorted(services.items(), key=lambda x: -x[1])),
        "files": [LONG_CSV.name, PORT_CSV.name],
        "excluded": len({r["email"] for r in left_out}),
        "excluded_rows": left_out,
    }


def bad_addresses():
    """Addresses that failed or bounced before (bad_emails.csv), so a rebuild leaves them out."""
    path = OUT_DIR / "bad_emails.csv"
    if not path.exists():
        return set()
    with path.open(encoding="utf-8-sig", newline="") as f:
        return {r["email"].lower() for r in csv.DictReader(f) if r.get("status") in ("removed", "waiting")}


def main():
    src = Path(sys.argv[1] if len(sys.argv) > 1 else DEFAULT_INPUT)
    try:
        s = rebuild(src, exclude=bad_addresses())
    except ValueError as e:
        sys.exit(str(e))
    print(f"Ports: {s['ports']}")
    print(f"Rows (port + service + email): {s['rows']}")
    print(f"Unique emails overall: {s['unique_emails']}")
    print("Rows per service:", s["services"])
    if s["excluded"]:
        print(f"Left out {s['excluded']} addresses that failed or bounced before (see bad_emails.csv)")
    print(f"Wrote {' and '.join(s['files'])}")


if __name__ == "__main__":
    main()
