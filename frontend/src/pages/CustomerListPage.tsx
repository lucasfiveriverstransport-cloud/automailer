import { useEffect, useState } from "react";
import { cn } from "cn";
import { Download, FileSpreadsheet, FolderOpen, Link, Plus, RefreshCw, Undo2, Unlink } from "lucide-react";
import { ask } from "../components/confirm";
import { BusyButton, DropZone, Figures, Hint, More, Notice, PageHeader, Panel, Prose, TextField } from "../components/shared";
import { Button } from "../components/ui/button";
import { Checkbox } from "../components/ui/checkbox";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "../components/ui/dialog";
import { Input } from "../components/ui/input";
import { useApp } from "../context";
import { api, errorText, fmt, plural, post, saveText, uploadFile, when } from "../lib/api";
import type { CustomerCheckData, CustomerLink } from "../lib/types";
import { Choice, CountPanel } from "./CarrierListPage";

type AfterChange = (message: string) => Promise<void>;
type Reading = { name?: string; error?: string } | null;

export default function CustomerListPage({ active }: { active: boolean }) {
  const { st, refresh, toast, bump } = useApp();
  const [check, setCheck] = useState<{ data: CustomerCheckData; link: boolean } | null>(null);
  const [reading, setReading] = useState<Reading>(null);
  const [one, setOne] = useState({ email: "", group: "", name: "", company: "" });
  // a linked Excel file: look for its changes every few seconds while this page is open
  const link = st ? st.customer_link : null;
  const linkPath = link ? link.path : "";
  useEffect(() => {
    if (!linkPath || !active) return undefined;
    const t = setInterval(() => { if (!document.hidden) refresh().catch(() => {}); }, 6000);
    return () => clearInterval(t);
  }, [linkPath, active, refresh]);
  const linkRead = link ? link.read_at + link.customers : "";
  useEffect(() => { if (linkRead) bump("customers"); }, [linkRead, bump]);
  if (!st) return <PageHeader title="Customer list" sub="Your customers, in groups. They are kept apart from carriers." />;
  const groups = st.customer_groups || [];
  const linkedGroups = new Set((link ? link.groups : []).map((g) => g.toLowerCase()));

  const afterChange: AfterChange = async (message) => {
    bump("customers");
    await refresh();
    toast(message);
  };
  const upload = async (file?: File) => {
    if (!file) return;
    if (file.size > 25 * 1024 * 1024) throw new Error("That file is too big (over 25 MB).");
    setReading({ name: file.name });
    setCheck(null);
    try {
      setCheck({ data: await uploadFile<CustomerCheckData>("/api/customers/upload", file), link: false });
      setReading(null);
    } catch (e) {
      setReading({ error: errorText(e) });
      throw e;
    }
  };

  return (
    <>
      <PageHeader title="Customer list" sub="Your customers, in groups. They are kept apart from carriers.">
        <BusyButton variant="ghost" disabled={!st.can_undo_customers} onClick={async () => {
          if (!(await ask({ title: "Undo the last change?", yes: "Undo it", text: "Your customer list goes back to how it was before the last change." }))) return;
          await afterChange((await post("/api/customers/undo")).message);
        }}><Undo2 />Undo last change</BusyButton>
        <BusyButton variant="outline" disabled={!st.customers} onClick={async () => { const r = await api("/api/customers/download"); saveText(r.filename, r.csv); }}>
          <Download />Download (Excel)
        </BusyButton>
      </PageHeader>

      {st.customers ? (
        <Panel className="mb-6">
          <Figures items={[{ n: st.customers.unique_emails, text: "customer email addresses", tone: "main" },
            { n: st.customers.groups, text: plural(st.customers.groups, "group", "groups") },
            ...(link ? [{ n: link.customers, text: "follow your Excel file" }] : [])]} />
        </Panel>
      ) : <Notice kind="warn" className="mb-6 text-sm">{st.customers_error || "You have no customer list yet. Add one from a file below."}</Notice>}

      <div className="grid items-start gap-6 lg:grid-cols-2">
        <div className="min-w-0 space-y-3">
          <CountPanel title="Groups" sub={st.customers ? `Last changed ${when(st.customers.updated)}.` : ""} find="Find a group" nothing="No groups yet." rows={groups}
            mark={(n) => linkedGroups.has(n.toLowerCase()) && <FileSpreadsheet className="size-4 shrink-0 text-success" aria-label="Follows your Excel file" />} />
          <Hint className="px-1">Addresses that failed, bounced or are on the do-not-email list stay here but are always skipped when sending.</Hint>
        </div>
        <div className="min-w-0 space-y-6">
          <LinkCard link={link} afterChange={afterChange} onCheck={(data) => setCheck(data && { data, link: true })} />
          <Panel title="Add customers from a file" sub="You see what was found before anything is saved.">
            <DropZone onFile={upload} accept=".xlsx,.csv,.txt,text/csv" title="Drop your customer file here, or click to choose it"
              hint="Excel (.xlsx) or CSV. Messy is fine: every sheet is searched." />
            {reading && <Notice kind={reading.error ? "err" : "info"} className="mt-4">{reading.error || `Reading ${reading.name}…`}</Notice>}
            <More title="How are the customers read?" className="mt-4">
              <Prose>
                <ul>
                  <li>Every sheet with email addresses becomes a <b>group</b> named after the sheet. You can rename it before saving,
                    and send to one group at a time.</li>
                  <li>Columns like <b>Company</b>, <b>Name of person</b>, <b>Main contact</b> or <b>City</b> are picked up when the
                    sheet has a heading row. A company written on its own row, with its address and emails on the next row, works too.</li>
                  <li>A company name is kept only when it matches the email address (so an importer's name is not put on their
                    forwarder's address). A contact name is kept only when the row has one address or the name matches it.</li>
                  <li>Rows marked <b>DND</b>, "do not email" or "not interested" can go straight onto the do-not-email list.</li>
                </ul>
              </Prose>
            </More>
          </Panel>
          <Panel title="Add one customer">
            <div className="grid gap-4 sm:grid-cols-2">
              <TextField title="Email" type="email" placeholder="john@customer.com" value={one.email} onChange={(e) => setOne({ ...one, email: e.target.value })} />
              <TextField title="Group" list="groupOptions" placeholder="e.g. Importers" value={one.group} onChange={(e) => setOne({ ...one, group: e.target.value })} />
              <TextField title="Contact name" optional placeholder="e.g. John Smith" value={one.name} onChange={(e) => setOne({ ...one, name: e.target.value })} />
              <TextField title="Company" optional placeholder="e.g. ABC Imports Inc." value={one.company} onChange={(e) => setOne({ ...one, company: e.target.value })} />
            </div>
            <BusyButton className="mt-5" busyText="Adding…" onClick={async () => {
              const r = await post("/api/customers/add-one", one);
              setOne((o) => ({ ...o, email: "", name: "", company: "" }));
              await afterChange(r.message);
            }}><Plus />Add customer</BusyButton>
            <datalist id="groupOptions">{groups.map((g) => <option key={g.name} value={g.name} />)}</datalist>
          </Panel>
        </div>
      </div>

      <Dialog open={!!check} onOpenChange={(o) => { if (!o) setCheck(null); }}>
        <DialogContent id="custCheck" className="flex max-h-[min(90vh,60rem)] flex-col gap-0 p-0 sm:max-w-4xl"
          onOpenAutoFocus={(e) => e.preventDefault()} onInteractOutside={(e) => e.preventDefault()}>
          {check && <CustCheck key={check.data.id} c={check.data} link={check.link} onDone={() => setCheck(null)} afterChange={afterChange} />}
        </DialogContent>
      </Dialog>
    </>
  );
}

// A customer Excel file on this PC that the list follows: every Save in Excel updates the linked groups
const CUSTOMER_SHEET = /custom|client|importer|shipper|consignee/i;

function LinkCard({ link, afterChange, onCheck }:
  { link: CustomerLink | null; afterChange: AfterChange; onCheck: (c: CustomerCheckData | null) => void }) {
  const [path, setPath] = useState("");
  const [reading, setReading] = useState<Reading>(null);

  const readFile = async (p: string) => {
    setReading({ name: p });
    onCheck(null);
    try {
      onCheck(await post<CustomerCheckData>("/api/customers/link/read", { path: p }));
      setReading(null);
    } catch (e) {
      setReading({ error: errorText(e) });
      throw e;
    }
  };
  const choose = async () => {
    const r = await post<{ path: string }>("/api/customers/link/choose");
    if (r.path) { setPath(r.path); await readFile(r.path); }
  };
  const status = reading && <Notice kind={reading.error ? "err" : "info"} className="mt-4">{reading.error || `Reading ${reading.name}…`}</Notice>;

  if (!link) return (
    <Panel id="linkCard" title="Link your customer Excel file" sub="Every time you press Save in Excel, the list here updates by itself.">
      <BusyButton busyText="Choose the file in the window that opened…" onClick={choose}><FolderOpen />Choose the Excel file</BusyButton>
      <Hint className="mt-2">A Windows file window opens. If you don't see it, it may be behind this one: press Alt+Tab. Files in your OneDrive folder work too.</Hint>
      {status}
      <More title="Or paste where it is saved" className="mt-4">
        <div className="flex items-end gap-2">
          <TextField title="Location of the file" className="flex-1" placeholder={"C:\\Users\\you\\OneDrive\\Documents\\Customers.xlsx"} value={path} onChange={(e) => setPath(e.target.value)} />
          <BusyButton variant="outline" busyText="Reading…" onClick={() => readFile(path)}>Use this file</BusyButton>
        </div>
        <Hint className="mt-1.5">In File Explorer: hold Shift, right-click the file, Copy as path.</Hint>
      </More>
    </Panel>
  );
  return (
    <Panel id="linkCard" title="Linked Excel file">
      <div className="flex items-start gap-3">
        <span className="grid size-10 shrink-0 place-items-center rounded-lg bg-success-soft text-success"><FileSpreadsheet className="size-5" /></span>
        <div className="min-w-0">
          <div className="truncate font-medium" title={link.folder}>{link.name}</div>
          <Hint>{link.read_at ? `Last read ${link.read_at}, file saved ${link.file_saved}.` : link.folder}</Hint>
        </div>
      </div>
      <dl className="mt-4 space-y-1.5 text-[13px]">
        <div className="flex gap-3"><dt className="w-20 shrink-0 text-muted-foreground">Groups</dt><dd>{link.groups.join(", ")}</dd></div>
        {link.unused.length > 0 && <div className="flex gap-3"><dt className="w-20 shrink-0 text-muted-foreground">Not used</dt><dd className="text-muted-foreground">{link.unused.join(", ")}</dd></div>}
      </dl>
      <div className="mt-4 space-y-3">
        {link.error && <Notice kind="err">{link.error}</Notice>}
        {link.held && <Notice kind="warn">{link.held}</Notice>}
        {link.gone.length > 0 && (
          <Notice kind="warn">{`These linked sheets are not in the file any more: ${link.gone.join(", ")}. Their groups are now empty. ` +
            "If a sheet was renamed in Excel, press Change sheets and tick it again."}</Notice>
        )}
        {!link.error && !link.held && <Notice kind="ok">Press Save in Excel and these groups update here within a few seconds.</Notice>}
      </div>
      {status}
      <div className="mt-4 flex flex-wrap gap-2">
        <BusyButton variant="outline" busyText="Reading…" onClick={async () => {
          const r = await post("/api/customers/link/sync");
          await afterChange(`Read ${link.name}: ${fmt(r.linked_customers)} customers in the linked groups.`);
        }}><RefreshCw />Read it now</BusyButton>
        <BusyButton variant="outline" busyText="Reading…" onClick={() => readFile(link.path)}>Change sheets</BusyButton>
        <BusyButton variant="ghost" onClick={async () => {
          if (!(await ask({ title: `Stop following ${link.name}?`, yes: "Unlink",
            text: "Your customers stay on the list as they are now; they just stop updating from the file." }))) return;
          await afterChange((await post("/api/customers/link/remove")).message);
        }}><Unlink />Unlink</BusyButton>
      </div>
    </Panel>
  );
}

// The sheets found in the uploaded (or linked) file: tick, rename, then add, replace or link
function CustCheck({ c, onDone, afterChange, link }: { c: CustomerCheckData; link: boolean; onDone: () => void; afterChange: AfterChange }) {
  const { st, toast, guard } = useApp();
  const [sheets, setSheets] = useState(() => c.sheets.map((s) => {
    const before = (c.link_choices || []).find((x) => x.sheet === s.sheet);
    if (before) return { sheet: s.sheet, group: before.group || s.group, on: before.on === true };
    return { sheet: s.sheet, group: s.group, on: link ? (c.link_choices ? false : s.on && CUSTOMER_SHEET.test(s.sheet)) : s.on };
  }));
  const [addDnd, setAddDnd] = useState(c.link_add_dnd ?? true);
  const [linking, setLinking] = useState(false);
  const [linkErr, setLinkErr] = useState("");
  const [okReplace, setOkReplace] = useState(false);
  const set = (i: number, patch: Partial<(typeof sheets)[number]>) => setSheets((list) => list.map((s, j) => (j === i ? { ...s, ...patch } : s)));
  const ticked = c.sheets.filter((_, i) => sheets[i].on);
  const allDnd = [...new Set(c.sheets.flatMap((s) => s.dnd))];
  const body = () => sheets.map((s) => ({ ...s, group: s.group.trim() }));
  const groupsWord = (n: number) => `${fmt(n)} ${plural(n, "group", "groups")}`;

  const apply = (mode: "add" | "replace") => guard(async () => {
    if (!sheets.some((s) => s.on)) { toast("Tick at least one sheet.", true); return; }
    if (mode === "replace" && c.current && !(await ask({ title: "Replace your whole customer list?", yes: "Replace it", danger: true,
      text: `${fmt(c.current)} addresses are swapped for the ticked sheets.\n\nYou can go back with "Undo last change".` }))) return;
    const res = await post("/api/customers/apply", { id: c.id, mode, sheets: body(), add_dnd: addDnd });
    onDone();
    await afterChange(`Customer list ${mode === "add" ? "updated" : "saved"}: ${fmt(res.unique_emails)} addresses in ${groupsWord(res.groups)}.` +
      (res.dnd_added ? ` ${fmt(res.dnd_added)} added to the do-not-email list.` : ""));
  });

  const ours = new Set((st?.customer_link ? st.customer_link.groups : []).map((g) => g.toLowerCase()));
  const replaced = !link ? [] : (st?.customer_groups || []).map((g) => g.name)
    .filter((n) => !ours.has(n.toLowerCase()) && sheets.some((s) => s.on && s.group.trim().toLowerCase() === n.toLowerCase()));
  const names = replaced.map((n) => `"${n}"`).join(", ");
  const doLink = async () => {
    if (!sheets.some((s) => s.on)) { setLinkErr("Tick at least one sheet first."); return; }
    if (replaced.length && !okReplace) { setLinkErr(`Tick the box above first, to say ${names} may be replaced.`); return; }
    setLinking(true);
    setLinkErr("");
    try {
      const r = await post("/api/customers/link/apply", { id: c.id, sheets: body(), add_dnd: addDnd });
      onDone();
      await afterChange(`Linked ${c.filename}: ${fmt(r.linked_customers)} customers in ${groupsWord(r.link.groups.length)} now follow the file.` +
        (r.dnd_added ? ` ${fmt(r.dnd_added)} added to the do-not-email list.` : ""));
    } catch (e) {
      setLinkErr(errorText(e));
      toast(errorText(e), true);
    } finally {
      setLinking(false);
    }
  };

  return (
    <>
      <DialogHeader className="border-b px-6 py-5">
        <DialogTitle>{link ? "Which sheets hold customers?" : "What we found"}</DialogTitle>
        <DialogDescription>{`${c.filename}. Each ticked sheet becomes a group; you can rename it here.`}</DialogDescription>
      </DialogHeader>
      <div className="min-h-0 flex-1 overflow-auto">
        <ul className="divide-y">
          {c.sheets.map((s, i) => (
            <li key={s.sheet} className={cn("flex items-start gap-4 px-6 py-4 transition-colors", sheets[i].on && "bg-info-soft/60")}>
              <Checkbox className="mt-2.5" aria-label={`Use sheet ${s.sheet}`} checked={sheets[i].on} onCheckedChange={(v) => set(i, { on: v === true })} />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-x-5 gap-y-2">
                  <div className="w-64"><Input maxLength={60} aria-label="Group name" value={sheets[i].group} onChange={(e) => set(i, { group: e.target.value })} /></div>
                  <span className="text-[13px] text-muted-foreground">{`Sheet "${s.sheet}"`}</span>
                </div>
                <p className="mt-2 text-[13px] tabular-nums"><b className="font-semibold">{fmt(s.emails)}</b> emails, <b className="font-semibold">{fmt(s.new)}</b> new
                  <span className="text-muted-foreground">{`. ${fmt(s.with_company)} with a company, ${fmt(s.with_name)} with a contact name.`}
                    {s.dnd.length > 0 && ` ${fmt(s.dnd.length)} marked DND or not interested.`}
                    {s.skipped_later > 0 && ` ${fmt(s.skipped_later)} on the do-not-email or bounced list (skipped when sending).`}</span></p>
                {s.warnings.map((w) => <Notice key={w} kind="warn" className="mt-2 py-1.5">{w}</Notice>)}
                <More title="Examples" className="mt-2">
                  <div className="space-y-0.5 text-[13px] text-muted-foreground">{s.sample.map((r, k) => <div key={k}>{[r.email, r.name, r.company, r.city].filter(Boolean).join(" · ")}</div>)}</div>
                </More>
              </div>
            </li>
          ))}
        </ul>
        {c.skipped.length > 0 && <Hint className="border-t px-6 py-3">{`Left out, no email addresses: ${c.skipped.join(", ")}.`}</Hint>}
      </div>
      <div className="space-y-3 border-t bg-muted/40 px-6 py-4">
        {allDnd.length > 0 && (
          <label className="flex items-start gap-2.5 text-[13px]" title={allDnd.join(", ")}>
            <Checkbox className="mt-0.5 bg-card" checked={addDnd} onCheckedChange={(v) => setAddDnd(v === true)} />
            <span>{`Put the ${fmt(allDnd.length)} marked DND or "not interested" on the do-not-email list (from the ticked sheets)`}</span>
          </label>
        )}
        {replaced.length > 0 && (
          <Notice kind="warn">
            <label className="flex items-start gap-2.5">
              <Checkbox id="okReplace" className="mt-0.5 bg-card" checked={okReplace} onCheckedChange={(v) => { setOkReplace(v === true); setLinkErr(""); }} />
              <span><b className="font-semibold">{`Yes, replace my ${plural(replaced.length, "group", "groups")} ${names} with what the file has.`}</b>{" "}
                From now on it follows the file. You can go back with "Undo last change".</span>
            </label>
          </Notice>
        )}
        {linkErr && <Notice kind="err">{linkErr}</Notice>}
        <div className="flex flex-wrap gap-3">
          {link ? (
            <Choice id="linkBtn" icon={<Link />} title={linking ? "Linking… this takes a few seconds" : "Link this file"} disabled={linking} onClick={doLink}>
              The ticked sheets update every time you press Save in Excel. Your other groups stay as they are.</Choice>
          ) : c.current ? (
            <>
              <Choice icon={<Plus />} title="Add to my list" onClick={apply("add")}>Keeps everyone already on your list and adds the ticked sheets.</Choice>
              <Choice icon={<RefreshCw />} danger title="Replace my whole list" onClick={apply("replace")}>{`Your ${fmt(c.current)} addresses are swapped for the ticked sheets. You can undo it.`}</Choice>
            </>
          ) : <Choice icon={<Plus />} title="Save as my customer list" onClick={apply("replace")}>Save the ticked sheets as your customer list.</Choice>}
        </div>
        <div className="flex items-center justify-between gap-4">
          <span className="text-[13px] font-medium">{ticked.length ? `${fmt(ticked.length)} ${plural(ticked.length, "sheet", "sheets")} ticked, up to ${fmt(ticked.reduce((n, s) => n + s.emails, 0))} addresses.`
            : "Tick at least one sheet."}</span>
          <Button type="button" variant="ghost" size="sm" onClick={onDone}>Cancel</Button>
        </div>
      </div>
    </>
  );
}
