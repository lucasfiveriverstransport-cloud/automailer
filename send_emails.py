"""Send emails to carriers at chosen ports from your Microsoft 365 or Google Workspace
mailbox (command line). Which one is set in settings.ini ([account] provider = microsoft / google).
For the point-and-click screen, run web_app.py (or double-click "Start Carrier Mailer.bat").

Run these from this folder:

  python send_emails.py ports                    list every port and how many emails it has
  python send_emails.py ports Savannah           services and counts for one port
  python send_emails.py login                    sign in to Microsoft or Google (opens your browser)
  python send_emails.py send --port "Savannah, GA" --service Hazmat --template rate_request
         --details "shipment_type=Import; delivery=Gaffney, SC; equipment=40 HQ; commodity=Non Haz; weight=55050 lbs"
                                                 DRY RUN: shows recipients and a sample, sends nothing
     ... add --test-to you@yourcompany.com       sends ONE sample email, to you only
     ... add --send                              really sends, one email per address
  python send_emails.py bounces                  finds emails that bounced (Inbox), lists them in
                                                 bad_emails.csv, takes them off the carrier list and
                                                 moves those bounce emails to Deleted Items
                                                 (once first: python send_emails.py login --read-mail)

Built-in safety: dry run by default, one email per address (never a big CC list),
a pause between emails, a daily cap, unsubscribes.txt is always respected, and
send_log.db records every send, so re-running never emails the same person twice
for the same campaign (an interrupted run simply continues where it stopped).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mailer  # noqa: E402
from outlook_graph import AuthError, GraphError  # noqa: E402


def cmd_ports(args):
    rows = mailer.load_rows()
    if args.port:
        for p in mailer.resolve_ports([args.port], sorted({r["port"] for r in rows})):
            print(f"{p}: {len({r['email'] for r in rows if r['port'] == p})} unique emails")
            for s in mailer.service_counts(rows, p):
                print(f"   {s['name']:<22}{s['count']:>6}")
        return
    counts = mailer.port_counts(rows)
    for p in counts:
        print(f"{p['count']:>6}  {p['name']}")
    print(f'\n{len(counts)} ports. Details for one port: python send_emails.py ports "Savannah, GA"')


def cmd_login(args):
    who, name = mailer.make_client().login(read_mail=args.read_mail)
    print(f"Signed in as {name} <{who}>. You can send now.")


def report_bad(res):
    for r in res["new"]:
        note = "  (may be temporary, kept on the list)" if r["status"] == "not removed" else ""
        print(f"  {r['email']:<40} {r['ports'][:22]:<22} {r['what']}: {r['reason'][:60]}{note}")
    if res["removed"]:
        print(f"Took {res['removed']} address(es) off the carrier list. All of them are in {mailer.BAD.name}.")
    if res.get("cleared"):
        print(f"Moved {res['cleared']} bounce email(s) from your Inbox to Deleted Items.")
    if res.get("clear_failed"):
        print(f"{res['clear_failed']} bounce email(s) could not be moved; they are still in your Inbox.")
    if res["problem"]:
        print(res["problem"])


def cmd_bounces(args):
    client = mailer.make_client()
    if mailer.load_settings()["provider"] != "microsoft":
        sys.exit("Finding bounced emails works with Microsoft 365 only. Failed sends are still "
                 "recorded in bad_emails.csv automatically.")
    if not client.can_read_mail():
        sys.exit("First allow reading and clearing bounce emails: python send_emails.py login --read-mail")
    res = mailer.check_bad_emails(client, full=True)
    b = res["bounce"]
    print(f"Checked {b['checked']} Inbox emails received since {b['since']}: {b['notices']} bounce notices "
          f"({b['unmatched']} matched no carrier). {len(res['new'])} new failed or bounced addresses.")
    report_bad(res)


def parse_fields(items, details=""):
    """--field name=value (repeatable) and --details "name=value; name=value" (all in one)."""
    values = {}
    items = list(items or []) + [d for d in (details or "").split(";") if d.strip()]
    for item in items:
        key, sep, val = item.partition("=")
        if not sep or not key.strip():
            sys.exit(f'--field must look like name=value, for example --field "delivery=Gaffney, SC" (got: {item})')
        values[key.strip()] = val.strip()
    return values


def cmd_send(args):
    plan = mailer.plan_campaign(args.port, args.service or [], args.template, args.campaign, args.limit,
                                values=parse_fields(args.field, args.details),
                                include_signature=not args.no_signature,
                                extra_files=mailer.read_files(args.attach or []), resend=args.resend)
    preview = mailer.write_preview(plan)
    batch, todo = plan["batch"], plan["todo"]
    names = plan["attachment_names"]

    print(f"Campaign : {plan['campaign']}")
    print(f"Ports    : {'; '.join(plan['ports'])}")
    print(f"Services : {', '.join(plan['services']) if plan['services'] else 'all'}")
    print(f"Template : {plan['template']['path'].name}" + (f"   Attachments: {', '.join(names)}" if names else ""))
    if plan["fields"]:
        print("Details  : " + "; ".join(f"{mailer.field_label(f)} = "
                                        f"{plan['values'].get(f) or ('(optional)' if f in plan['optional'] else '(missing)')}"
                                        for f in plan["fields"]))
    print(f"Addresses: {len(plan['recips'])} unique  ({plan['n_done']} already sent in this campaign"
          f"{' - sending to them again' if plan['resend'] else ''}, "
          f"{plan['n_unsub']} unsubscribed)")
    print(f"Today    : {plan['sent_today']} sent so far, daily cap {plan['cap']}")
    print(f"This run : {len(batch)} to send"
          + (f", {len(todo) - len(batch)} left for later runs" if len(todo) > len(batch) else ""))
    print(f"Full list: {preview}" if preview else "(Could not write the preview file: close it in Excel.)")

    e = plan["sample_email"]
    text = mailer.html_to_text(e["preview"]) if e["html"] else e["body"]
    print(f"\n---------- sample email (to {plan['sample_to']}) ----------")
    print(f"Subject: {e['subject']}\n\n{text.rstrip()}")
    print("-" * 60 + ("\n(Formatted email; shown here as plain text.)" if e["html"] else ""))
    if plan["problems"]:
        print("Template needs fixing before a real send:")
        for p in plan["problems"]:
            print("  - " + p)

    if plan["spam_check"]:
        print("Could push it into spam (it can still be sent):")
        for x in plan["spam_check"]:
            print(f"  - {x['title']}. {x['text']}")

    if args.test_to:
        missing = [f for f in plan["fields"] if not plan["values"].get(f) and f not in plan["optional"]]
        if missing:
            sys.exit("\nNot sending the test: add the shipment details first, e.g. "
                     + " ".join(f'--field "{f}=..."' for f in missing))
        client = mailer.make_client()
        who, _ = client.me()
        mailer.send_test(client, plan, args.test_to)
        print(f"\nTest email sent from {who} to {args.test_to}. Nothing was sent to carriers.")
        return
    if not args.send:
        print("\nDRY RUN: nothing was sent. Add --send to send to the addresses marked 'will send'.")
        return
    if plan["problems"]:
        sys.exit("\nNot sending: fix the template first (see above).")
    if not batch:
        sys.exit("\nNothing to send now (everyone is done, unsubscribed, or today's cap is used up).")

    client = mailer.make_client()
    who, display = client.me()
    print(f"\nSending {len(batch)} emails from {display} <{who}>, one every "
          f"{mailer.gap_after(1, plan['delay'], plan['hourly_cap']):g}s. "
          "Ctrl+C stops safely.\n")
    res = mailer.send_batch(plan, client)
    if res["stopped"]:
        print("\n" + res["stopped"])
    print(f"\nDone: {res['sent']} sent, {res['failed']} failed. Every attempt is in {mailer.LOG_DB.name}.")
    # Addresses Microsoft refused, and carriers whose email bounced, come off the carrier list.
    reader = client if client.can_read_mail() else None
    if res["failed"] or reader:
        report_bad(mailer.check_bad_emails(reader))
    if reader:
        print("Bounces can take a few minutes to arrive: run  python send_emails.py bounces  later, "
              "or keep the Carrier Mailer screen open (it checks every 20 minutes).")
    elif mailer.load_settings()["provider"] == "microsoft":  # finding bounces works with Microsoft 365 only
        print("To catch bounced emails too, allow it once: python send_emails.py login --read-mail")
    if res["left"]:
        print(f"{res['left']} address(es) still to go for this campaign. Run the same command again to "
              "continue; people already emailed are skipped.")


def main():
    try:
        sys.stdout.reconfigure(errors="replace")
    except AttributeError:
        pass
    ap = argparse.ArgumentParser(description="Email carriers at chosen ports from Microsoft 365 or Google Workspace.",
                                 epilog=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("ports", help="list ports and email counts")
    p.add_argument("port", nargs="?", help="show the services for one port")
    lg = sub.add_parser("login", help="sign in to Microsoft 365 or Google (opens your browser)")
    lg.add_argument("--read-mail", action="store_true",
                    help="also allow reading bounce notices and moving them to Deleted Items (Microsoft 365 only)")
    sub.add_parser("bounces", help="find emails that bounced (Inbox, bounce notices only, Microsoft 365), list "
                                   "them in bad_emails.csv, take them off the carrier list and move those "
                                   "bounce emails to Deleted Items")
    s = sub.add_parser("send", help="preview a campaign (default) or send it with --send")
    s.add_argument("--port", action="append", required=True, help='e.g. "Savannah, GA" (repeat for several ports)')
    s.add_argument("--service", action="append", help="e.g. Hazmat (repeat for several; default: all services)")
    s.add_argument("--template", required=True, help="template name or file, e.g. rate_request")
    s.add_argument("--campaign", help="name in the log used to avoid duplicates (default: template + ports)")
    s.add_argument("--attach", action="append", help="file to attach (3 MB total at most)")
    s.add_argument("--field", action="append", metavar="NAME=VALUE",
                   help='shipment detail for the template, e.g. --field "equipment=40 HQ" (repeat)')
    s.add_argument("--details", metavar='"NAME=VALUE; NAME=VALUE"',
                   help='all shipment details in one, separated by ; e.g. "equipment=40 HQ; weight=55050 lbs"')
    s.add_argument("--no-signature", action="store_true", help="leave out signature.html")
    s.add_argument("--resend", action="store_true",
                   help="also email carriers already emailed in this campaign (do-not-email list still applies)")
    s.add_argument("--limit", type=int, help="send to at most this many addresses in this run")
    group = s.add_mutually_exclusive_group()
    group.add_argument("--test-to", help="send ONE sample to this address only")
    group.add_argument("--send", action="store_true", help="really send (without it this is a dry run)")
    args = ap.parse_args()
    if getattr(args, "test_to", None) and not mailer.EMAIL_RE.fullmatch(args.test_to):
        ap.error(f"--test-to is not an email address: {args.test_to}")
    try:
        {"ports": cmd_ports, "login": cmd_login, "send": cmd_send, "bounces": cmd_bounces}[args.cmd](args)
    except (mailer.UserError, AuthError) as e:
        sys.exit(str(e))
    except GraphError as e:
        sys.exit(f"The mail service said: {e}")
    except Exception as e:
        if mailer.network_problem(e):  # no internet, or the connection was cut off
            sys.exit(mailer.network_problem(e))
        raise


if __name__ == "__main__":
    main()
