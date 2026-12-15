import { useDeferredValue, useState, type ReactNode } from "react";
import { Download, Plus, RefreshCw, Undo2 } from "lucide-react";
import { ask } from "../components/confirm";
import { BusyButton, DropZone, Empty, Figures, Hint, More, Notice, PageHeader, Panel, Prose, SearchBox, TextField } from "../components/shared";
import { Badge } from "../components/ui/badge";
import { Button } from "../components/ui/button";
import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from "../components/ui/dialog";
import { Input } from "../components/ui/input";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "../components/ui/table";
import { useApp } from "../context";
import { api, errorText, fmt, plural, post, saveText, uploadFile, when } from "../lib/api";
import type { Count, ListCheckData } from "../lib/types";

export default function CarrierListPage() {
  const { st, refresh, toast, bump } = useApp();
  const [check, setCheck] = useState<ListCheckData | null>(null);        // what was found in an uploaded file
  const [reading, setReading] = useState<{ name?: string; error?: string } | null>(null);
  const [one, setOne] = useState({ email: "", port: "", service: "", name: "" });
  if (!st) return <PageHeader title="Carrier list" sub="The carriers you email, by port and service." />;

  const afterChange = async (message: string) => {
    bump("list");
    await refresh();
    toast(message);
  };
  const upload = async (file?: File) => {
    if (!file) return;
    if (file.size > 25 * 1024 * 1024) throw new Error("That file is too big (over 25 MB).");
    setReading({ name: file.name });
    setCheck(null);
    try {
      setCheck(await uploadFile<ListCheckData>("/api/list/upload", file));
      setReading(null);
    } catch (e) {
      setReading({ error: errorText(e) });
      throw e;
    }
  };

  return (
    <>
      <PageHeader title="Carrier list" sub="The carriers you email, by port and service.">
        <BusyButton variant="ghost" disabled={!st.can_undo_list} onClick={async () => {
          if (!(await ask({ title: "Undo the last change?", yes: "Undo it", text: "Your carrier list goes back to how it was before the last change." }))) return;
          await afterChange((await post("/api/list/undo")).message);
        }}><Undo2 />Undo last change</BusyButton>
        <BusyButton variant="outline" disabled={!st.list} onClick={async () => { const r = await api("/api/list/download"); saveText(r.filename, r.csv); }}>
          <Download />Download (Excel)
        </BusyButton>
      </PageHeader>

      {st.list ? (
        <Panel className="mb-6">
          <Figures items={[{ n: st.list.unique_emails, text: "carrier email addresses", tone: "main" }, { n: st.list.ports, text: plural(st.list.ports, "port", "ports") },
            { n: st.services_all.length, text: plural(st.services_all.length, "service type", "service types") }]} />
        </Panel>
      ) : <Notice kind="warn" className="mb-6 text-sm">{st.list_error || "You have no carrier list yet. Add one from a file below."}</Notice>}

      <div className="grid items-start gap-6 lg:grid-cols-2">
        <CountPanel title="Ports" sub={st.list ? `Last changed ${when(st.list.updated)}.` : ""} find="Find a port" nothing="No ports yet." rows={st.ports} />
        <div className="min-w-0 space-y-6">
          <Panel title="Add carriers from a file" sub="You see what was found before anything is saved.">
            <DropZone onFile={upload} accept=".xlsx,.csv,.txt,text/csv" title="Drop your file here, or click to choose it" hint="Excel (.xlsx) or CSV" />
            {reading && <Notice kind={reading.error ? "err" : "info"} className="mt-4">{reading.error || `Reading ${reading.name}…`}</Notice>}
            <More title="What should my file look like?" className="mt-4">
              <Prose>
                <p>The easiest is one row per carrier, with a top row of column names:</p>
                <div className="overflow-hidden rounded-md border text-foreground">
                  <Table className="text-[13px] [&_td]:px-2.5 [&_th]:px-2.5">
                    <TableHeader><TableRow>{["Port", "Service", "Email", "Name"].map((t) => <TableHead key={t}>{t}</TableHead>)}</TableRow></TableHeader>
                    <TableBody>
                      <TableRow><TableCell>Savannah, GA</TableCell><TableCell>Hazmat</TableCell><TableCell>dispatch@carrier.com</TableCell><TableCell>ABC Trucking</TableCell></TableRow>
                      <TableRow><TableCell>Charleston, SC</TableCell><TableCell>Overweight</TableCell><TableCell>rates@other.com</TableCell><TableCell /></TableRow>
                    </TableBody>
                  </Table>
                </div>
                <ul>
                  <li>Only the <b>Email</b> column is required. Several emails in one cell are fine.</li>
                  <li>No <b>Port</b> column? You will be asked which port the carriers are for.</li>
                  <li>No <b>Service</b> column? They are listed as "General".</li>
                  <li>Your original workbook (one sheet per port, one column per service) works too.</li>
                  <li>To change many at once: download your list, change it in Excel, and upload it again with <b>Replace my whole list</b>.</li>
                </ul>
                <BusyButton variant="outline" size="sm" onClick={async () => { const r = await api("/api/list/example"); saveText(r.filename, r.csv); }}>
                  <Download />Download an example file
                </BusyButton>
              </Prose>
            </More>
          </Panel>

          <Panel title="Add one carrier">
            <div className="grid gap-4 sm:grid-cols-2">
              <TextField title="Email" type="email" placeholder="dispatch@carrier.com" value={one.email} onChange={(e) => setOne({ ...one, email: e.target.value })} />
              <TextField title="Port" list="portOptions" placeholder="e.g. Savannah, GA" value={one.port} onChange={(e) => setOne({ ...one, port: e.target.value })} />
              <TextField title="Service" optional list="serviceOptions" placeholder="Empty = General" value={one.service} onChange={(e) => setOne({ ...one, service: e.target.value })} />
              <TextField title="Name" optional placeholder="e.g. ABC Trucking" value={one.name} onChange={(e) => setOne({ ...one, name: e.target.value })} />
            </div>
            <BusyButton className="mt-5" busyText="Adding…" onClick={async () => {
              const r = await post("/api/list/add-one", one);
              setOne((o) => ({ ...o, email: "", name: "" }));
              await afterChange(r.message);
            }}><Plus />Add carrier</BusyButton>
          </Panel>
        </div>
      </div>
      <datalist id="portOptions">{st.ports.map((p) => <option key={p.name} value={p.name} />)}</datalist>
      <datalist id="serviceOptions">{st.services_all.map((v) => <option key={v} value={v} />)}</datalist>

      <Dialog open={!!check} onOpenChange={(o) => { if (!o) setCheck(null); }}>
        <DialogContent id="listCheck" className="flex max-h-[min(90vh,56rem)] flex-col gap-0 p-0 sm:max-w-2xl"
          onOpenAutoFocus={(e) => { if (!check?.needs_port) e.preventDefault(); }} onInteractOutside={(e) => e.preventDefault()}>
          {check && <ListCheck key={check.id} c={check} setCheck={setCheck} afterChange={afterChange} />}
        </DialogContent>
      </Dialog>
    </>
  );
}

/** Names with a count each, which you can search */
export function CountPanel({ title, sub, find, nothing, rows, mark }:
  { title: string; sub: string; find: string; nothing: string; rows: Count[]; mark?: (name: string) => ReactNode }) {
  const [text, setText] = useState("");
  const q = useDeferredValue(text.trim().toLowerCase());
  const shown = rows.filter((r) => r.name.toLowerCase().includes(q));
  const most = Math.max(...rows.map((r) => r.count), 1);
  return (
    <Panel flush title={title} sub={sub} className="min-w-0"
      actions={rows.length > 8 && <SearchBox className="w-48" placeholder={find} aria-label={find} value={text} onChange={(e) => setText(e.target.value)} />}>
      {!shown.length ? <Empty className="border-t">{q ? "Nothing matches." : nothing}</Empty> : (
        <ul className="max-h-[42rem] divide-y overflow-auto border-t">
          {shown.map((r) => (
            <li key={r.name} className="flex items-center gap-4 px-5 py-2">
              <span className="flex min-w-0 flex-1 items-center gap-2"><span className="truncate">{r.name}</span>{mark?.(r.name)}</span>
              <span className="h-1.5 w-24 overflow-hidden rounded-full bg-muted" aria-hidden="true">
                <span className="block h-full rounded-full bg-primary/45" style={{ width: `${(100 * r.count) / most}%` }} /></span>
              <span className="w-14 text-right tabular-nums">{fmt(r.count)}</span>
            </li>
          ))}
        </ul>
      )}
    </Panel>
  );
}

/** A big button for a choice, with a line that says what it does */
export function Choice({ icon, title, children, danger, ...rest }:
  { icon: ReactNode; title: string; children: ReactNode; danger?: boolean; id?: string; disabled?: boolean; onClick: () => void }) {
  return (
    <button type="button" {...rest} data-danger={danger || undefined}
      className="flex flex-1 basis-60 items-start gap-3 rounded-lg border border-input bg-card px-4 py-3 text-left transition-colors outline-none hover:border-primary hover:bg-info-soft focus-visible:border-ring focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:opacity-60 data-danger:hover:border-destructive data-danger:hover:bg-danger-soft [&_svg]:mt-0.5 [&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:text-primary data-danger:[&_svg]:text-destructive">
      {icon}
      <span><span className="block font-medium">{title}</span><span className="block text-[13px] leading-relaxed text-muted-foreground">{children}</span></span>
    </button>
  );
}

// What was found in the uploaded file, and the Add / Replace choice
function ListCheck({ c, setCheck, afterChange }:
  { c: ListCheckData; setCheck: (c: ListCheckData | null) => void; afterChange: (m: string) => Promise<void> }) {
  const { toast, guard } = useApp();
  const [portText, setPortText] = useState(c.port || "");

  const recheck = async () => {
    if (!portText.trim()) { toast("Type the port name first.", true); return; }
    setCheck(await post<ListCheckData>("/api/list/check", { id: c.id, port: portText.trim() }));
  };
  const apply = (mode: "add" | "replace") => guard(async () => {
    if (mode === "replace" && c.current_rows && !(await ask({ title: "Replace your whole carrier list?", yes: "Replace it", danger: true,
      text: `${fmt(c.current_rows)} entries are swapped for the ${fmt(c.rows)} entries in ${c.filename}. Carriers that are not in this file ` +
        "will no longer be emailed.\n\nYou can go back with \"Undo last change\"." }))) return;
    const res = await post("/api/list/apply", { id: c.id, mode, port: c.port || "" });
    setCheck(null);
    const left = res.excluded ? ` Left out ${fmt(res.excluded)} that failed or bounced before.` : "";
    await afterChange(mode === "add"
      ? `Added ${fmt(res.added)} new ${plural(res.added, "entry", "entries")}. Your list now has ${fmt(res.unique_emails)} email addresses.` + left
      : `Carrier list ${c.current_rows ? "replaced" : "saved"}: ${fmt(res.ports)} ${plural(res.ports, "port", "ports")}, ${fmt(res.unique_emails)} email addresses.` + left);
  });

  return (
    <>
      <DialogHeader className="border-b px-6 py-5">
        <DialogTitle>What we found</DialogTitle>
        <DialogDescription>{c.filename}</DialogDescription>
      </DialogHeader>
      <div className="min-h-0 space-y-4 overflow-auto px-6 py-5">
        {(c.needs_port || c.no_port > 0) && (
          <Notice kind="warn">
            <b className="font-semibold">{c.needs_port ? "Which port are these carriers for?" : `${fmt(c.no_port)} ${plural(c.no_port, "row has", "rows have")} no port.`}</b>{" "}
            {c.needs_port ? "Your file has no Port column, so type the port they all belong to." : "Type a port to add them under it, or carry on without them."}
            <div className="mt-2.5 flex gap-2">
              <Input list="portOptions" aria-label="Port" placeholder="e.g. Savannah, GA" value={portText} autoFocus={c.needs_port} autoComplete="off"
                onChange={(e) => setPortText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") guard(recheck)(); }} />
              <BusyButton busyText="Checking…" onClick={recheck}>Continue</BusyButton>
            </div>
          </Notice>
        )}
        {!c.needs_port && (
          <>
            <Figures items={[{ n: c.unique_emails, text: "carrier email addresses", tone: "main" }, { n: c.ports, text: plural(c.ports, "port", "ports") },
              { n: c.new_rows, text: "not on your list yet" }]} />
            {c.bad_count > 0 && (
              <Notice kind="warn">{`${fmt(c.bad_count)} ${plural(c.bad_count, "entry was", "entries were")} not a valid email address and will be left out, for example: `}
                <b className="font-semibold">{c.bad_examples.slice(0, 4).join(", ")}</b></Notice>
            )}
            {c.blocked > 0 && (
              <Notice kind="info">{`${fmt(c.blocked)} ${plural(c.blocked, "address", "addresses")} in this file failed or bounced before and will be left out. ` +
                "You can put one back on the Bounced & do-not-email page."}</Notice>
            )}
            {c.skipped_sheets.length > 0 && (
              <Notice kind="info">{`Left out ${plural(c.skipped_sheets.length, "sheet", "sheets")} ${c.skipped_sheets.join(", ")}: the sheet name is not a port.`}</Notice>
            )}
            <More title="Ports in this file" open={c.ports <= 6}>
              <ul className="max-h-64 divide-y overflow-auto rounded-md border">
                {c.port_list.map((p) => (
                  <li key={p.name} className="flex items-center gap-2 px-4 py-2"><span className="min-w-0 truncate">{p.name}</span>
                    {c.new_ports.includes(p.name) && c.current_rows > 0 && <Badge variant="outline" className="border-info-line bg-info-soft text-primary">New port</Badge>}
                    <span className="ml-auto tabular-nums">{fmt(p.count)}</span></li>
                ))}
              </ul>
            </More>
            <More title="First few rows, as they will be saved">
              <div className="overflow-hidden rounded-md border">
                <Table>
                  <TableHeader><TableRow>{["Port", "Service", "Email", "Name"].map((t) => <TableHead key={t}>{t}</TableHead>)}</TableRow></TableHeader>
                  <TableBody>{c.sample.map((r, i) => (
                    <TableRow key={i}><TableCell>{r.port}</TableCell><TableCell>{r.service}</TableCell><TableCell>{r.email}</TableCell><TableCell>{r.name}</TableCell></TableRow>
                  ))}</TableBody>
                </Table>
              </div>
            </More>
          </>
        )}
      </div>
      <div className="border-t bg-muted/40 px-6 py-4">
        {!c.needs_port && (
          <div className="mb-3 flex flex-wrap gap-3">
            {c.current_rows ? (
              <>
                <Choice icon={<Plus />} title="Add to my list" onClick={apply("add")}>{`Keeps everyone on your list and adds the ${fmt(c.new_rows)} new ${plural(c.new_rows, "entry", "entries")}.`}</Choice>
                <Choice icon={<RefreshCw />} danger title="Replace my whole list" onClick={apply("replace")}>{`Your ${fmt(c.current_rows)} entries are swapped for this file. You can undo it.`}</Choice>
              </>
            ) : <Choice icon={<Plus />} title="Use this list" onClick={apply("replace")}>Save these carriers as your carrier list.</Choice>}
          </div>
        )}
        <div className="flex items-center justify-between"><Hint>Nothing is saved until you choose.</Hint>
          <Button type="button" variant="ghost" size="sm" onClick={() => setCheck(null)}>Cancel</Button></div>
      </div>
    </>
  );
}
