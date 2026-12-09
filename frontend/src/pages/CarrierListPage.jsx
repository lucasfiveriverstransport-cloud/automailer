import { useState } from "react";
import { useApp } from "../context.js";
import { api, fmt, saveText, uploadHeaders } from "../lib.js";
import { BusyButton, DropZone, Notice, PageHead, Stat, Steps } from "../components/ui.jsx";

export default function CarrierListPage() {
  const { st, refresh, toast, bump } = useApp();
  const [check, setCheck] = useState(null);        // what was found in an uploaded file
  const [reading, setReading] = useState(null);    // { name } while a file is read, or { error }
  const [one, setOne] = useState({ email: "", port: "", service: "", name: "" });
  if (!st) return <PageHead title="Carrier list" sub="The carriers you email, by port and service." />;

  const afterChange = async (message) => {
    bump("list");
    await refresh();
    toast(message);
  };
  const upload = async (file) => {
    if (!file) return;
    if (file.size > 25 * 1024 * 1024) throw new Error("That file is too big (over 25 MB).");
    setReading({ name: file.name });
    setCheck(null);
    try {
      setCheck(await api("/api/list/upload", { method: "POST", raw: file, headers: uploadHeaders(file) }));
      setReading(null);
    } catch (e) {
      setReading({ error: e.message });
      throw e;
    }
  };
  const step = check ? (check.needs_port ? 2 : 3) : 1;

  return (
    <>
      <PageHead title="Carrier list" sub="The carriers you email, by port and service." />
      <div className="card">
        <h2>Your carrier list</h2>
        {st.list ? (
          <>
            <div className="stats">
              <Stat main n={st.list.unique_emails} text="carrier email addresses" />
              <Stat n={st.list.ports} text="ports" />
              <Stat n={st.services_all.length} text="service types" />
            </div>
            <p className="hint" style={{ marginTop: 0 }}>{`Last changed ${st.list.updated}.`}</p>
            <details>
              <summary>See every port</summary>
              <CountTable head="Port" countHead="Carriers" rows={st.ports.map((p) => [p.name, p.count])} />
            </details>
          </>
        ) : <Notice kind="warn">You have no carrier list yet. Add one from a file below.</Notice>}
        <div className="actions">
          <BusyButton disabled={!st.list} onClick={async () => { const r = await api("/api/list/download"); saveText(r.filename, r.csv); }}>
            ⬇ Download my list (opens in Excel)
          </BusyButton>
          <BusyButton disabled={!st.can_undo_list} onClick={async () => {
            if (!window.confirm("Go back to your carrier list as it was before the last change?")) return;
            const r = await api("/api/list/undo", { method: "POST" });
            await afterChange(r.message);
          }}>↶ Undo last change</BusyButton>
        </div>
        <p className="hint">Tip: download your list, change it in Excel, save it, and upload it again below with{" "}
          <b>Replace my whole list</b>.</p>
      </div>

      <div className="card">
        <h2>Add carriers from a file</h2>
        <Steps items={["Choose your file", "Check what was found", "Add or replace"]} on={step} />
        <DropZone onFile={upload} accept=".xlsx,.csv,.txt,text/csv" title="Drag your file here, or click to choose it" hint="Excel (.xlsx) or CSV file" />
        <details>
          <summary>What should my file look like?</summary>
          <p>The easiest is one row per carrier, with a top row of column names:</p>
          <div className="tablewrap" style={{ maxWidth: 560 }}>
            <table>
              <thead><tr><th>Port</th><th>Service</th><th>Email</th><th>Name</th></tr></thead>
              <tbody>
                <tr><td>Savannah, GA</td><td>Hazmat</td><td>dispatch@carrier.com</td><td>ABC Trucking</td></tr>
                <tr><td>Charleston, SC</td><td>Overweight</td><td>rates@other.com</td><td /></tr>
              </tbody>
            </table>
          </div>
          <ul>
            <li>Only the <b>Email</b> column is required. Several emails in one cell are fine.</li>
            <li>No <b>Port</b> column? You will be asked which port the carriers are for.</li>
            <li>No <b>Service</b> column? They are listed as "General".</li>
            <li>Your original workbook (one sheet per port, one column per service) works too.</li>
          </ul>
          <BusyButton className="btn small" onClick={async () => { const r = await api("/api/list/example"); saveText(r.filename, r.csv); }}>
            ⬇ Download an example file
          </BusyButton>
        </details>
        {reading && (reading.error ? <Notice kind="err">{reading.error}</Notice> : <Notice kind="info">{`Reading ${reading.name}…`}</Notice>)}
        {check && <ListCheck c={check} setCheck={setCheck} afterChange={afterChange} />}
      </div>

      <div className="card">
        <h2>Add one carrier</h2>
        <div className="row">
          <label className="field grow"><span>Email</span>
            <input type="email" placeholder="dispatch@carrier.com" autoComplete="off" value={one.email}
              onChange={(e) => setOne({ ...one, email: e.target.value })} /></label>
          <label className="field grow"><span>Port</span>
            <input type="text" list="portOptions" placeholder="e.g. Savannah, GA" autoComplete="off" value={one.port}
              onChange={(e) => setOne({ ...one, port: e.target.value })} /></label>
        </div>
        <div className="row">
          <label className="field grow"><span>Service <span className="opt">(optional)</span></span>
            <input type="text" list="serviceOptions" placeholder="e.g. Hazmat (empty = General)" autoComplete="off" value={one.service}
              onChange={(e) => setOne({ ...one, service: e.target.value })} /></label>
          <label className="field grow"><span>Carrier or contact name <span className="opt">(optional)</span></span>
            <input type="text" placeholder="e.g. ABC Trucking" autoComplete="off" value={one.name}
              onChange={(e) => setOne({ ...one, name: e.target.value })} /></label>
        </div>
        <BusyButton className="btn primary" busyText="Adding…" onClick={async () => {
          const r = await api("/api/list/add-one", { method: "POST", body: one });
          setOne((o) => ({ ...o, email: "", name: "" }));
          await afterChange(r.message);
        }}>Add carrier</BusyButton>
        <datalist id="portOptions">{st.ports.map((p) => <option key={p.name} value={p.name} />)}</datalist>
        <datalist id="serviceOptions">{st.services_all.map((v) => <option key={v} value={v} />)}</datalist>
      </div>
    </>
  );
}

export function CountTable({ head, countHead, rows }) {
  return (
    <div className="tablewrap">
      <table>
        <thead><tr><th>{head}</th><th className="num">{countHead}</th></tr></thead>
        <tbody>{rows.map(([name, n]) => <tr key={name}><td>{name}</td><td className="num">{fmt(n)}</td></tr>)}</tbody>
      </table>
    </div>
  );
}

// What was found in the uploaded file, and the Add / Replace choice
function ListCheck({ c, setCheck, afterChange }) {
  const { toast, guard } = useApp();
  const [portText, setPortText] = useState(c.port || "");

  const recheck = async () => {
    if (!portText.trim()) { toast("Type the port name first.", true); return; }
    setCheck(await api("/api/list/check", { method: "POST", body: { id: c.id, port: portText.trim() } }));
  };
  const apply = (mode) => guard(async () => {
    if (mode === "replace" && c.current_rows &&
      !window.confirm(`Replace your whole carrier list (${fmt(c.current_rows)} entries) with the ${fmt(c.rows)} entries in ${c.filename}?\n\n` +
        "Carriers that are not in this file will no longer be emailed. You can undo this with \"Undo last change\".")) return;
    const res = await api("/api/list/apply", { method: "POST", body: { id: c.id, mode, port: c.port || "" } });
    setCheck(null);
    const left = res.excluded ? ` Left out ${fmt(res.excluded)} that failed or bounced before.` : "";
    await afterChange(mode === "add"
      ? `Added ${fmt(res.added)} new entr${res.added === 1 ? "y" : "ies"}. Your list now has ${fmt(res.unique_emails)} email addresses.` + left
      : `Carrier list ${c.current_rows ? "replaced" : "saved"}: ${fmt(res.ports)} port${res.ports === 1 ? "" : "s"}, ${fmt(res.unique_emails)} email addresses.` + left);
  });
  const cancel = <button className="btn small" type="button" onClick={() => setCheck(null)}>Cancel</button>;

  const askPort = (c.needs_port || c.no_port) ? (
    <Notice kind="warn">
      <b>{c.needs_port ? "Which port are these carriers for?" : `${fmt(c.no_port)} rows have no port.`}</b>
      <div>{c.needs_port ? "Your file has no Port column, so type the port they all belong to."
        : "Type a port to add them under it, or carry on without them."}</div>
      <div className="row" style={{ marginTop: 8 }}>
        <div className="grow">
          <input type="text" list="portOptions" placeholder="e.g. Savannah, GA" value={portText} autoFocus={c.needs_port}
            onChange={(e) => setPortText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") guard(recheck)(); }} />
        </div>
        <BusyButton className="btn primary" busyText="Checking…" onClick={recheck}>Continue</BusyButton>
      </div>
    </Notice>
  ) : null;

  if (c.needs_port) return <><h3 style={{ marginTop: 16 }}>{`What we found in ${c.filename}`}</h3>{askPort}{cancel}</>;
  return (
    <>
      <h3 style={{ marginTop: 16 }}>{`What we found in ${c.filename}`}</h3>
      {askPort}
      <div className="stats">
        <Stat main n={c.unique_emails} text="carrier email addresses" />
        <Stat n={c.ports} text={c.ports === 1 ? "port" : "ports"} />
        <Stat n={c.new_rows} text="not on your list yet" />
      </div>
      {c.bad_count > 0 && (
        <Notice kind="warn">
          {`${fmt(c.bad_count)} entr${c.bad_count === 1 ? "y was" : "ies were"} not a valid email address and will be left out, for example: `}
          <b>{c.bad_examples.slice(0, 4).join(" · ")}</b>
        </Notice>
      )}
      {c.blocked > 0 && (
        <Notice kind="info">{`${fmt(c.blocked)} address${c.blocked === 1 ? "" : "es"} in this file failed or bounced before and will be left out. ` +
          "See the Bounced & do-not-email tab to put one back."}</Notice>
      )}
      {c.skipped_sheets.length > 0 && (
        <Notice kind="info">{`Left out sheet${c.skipped_sheets.length === 1 ? "" : "s"} ${c.skipped_sheets.join(", ")}: the sheet name is not a port.`}</Notice>
      )}
      <details open={c.ports <= 6}>
        <summary>Ports in this file</summary>
        <div className="tablewrap">
          <table>
            <thead><tr><th>Port</th><th className="num">Carriers</th></tr></thead>
            <tbody>
              {c.port_list.map((p) => (
                <tr key={p.name}>
                  <td>{p.name}{c.new_ports.includes(p.name) && c.current_rows ? <span className="tag">new port</span> : null}</td>
                  <td className="num">{fmt(p.count)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
      <details>
        <summary>First few rows, as they will be saved</summary>
        <div className="tablewrap">
          <table>
            <thead><tr>{["Port", "Service", "Email", "Name"].map((t) => <th key={t}>{t}</th>)}</tr></thead>
            <tbody>{c.sample.map((r, i) => <tr key={i}><td>{r.port}</td><td>{r.service}</td><td>{r.email}</td><td>{r.name}</td></tr>)}</tbody>
          </table>
        </div>
      </details>
      {c.current_rows ? (
        <div className="choice">
          <button type="button" onClick={apply("add")}><b>➕ Add to my current list</b>
            <span className="hint">{`Keeps everyone already on your list and adds the ${fmt(c.new_rows)} new entries.`}</span></button>
          <button type="button" className="danger" onClick={apply("replace")}><b>🔄 Replace my whole list</b>
            <span className="hint">{`Your current list (${fmt(c.current_rows)} entries) is swapped for this file. You can undo it.`}</span></button>
        </div>
      ) : (
        <div className="choice">
          <button type="button" onClick={apply("replace")}><b>✔ Use this list</b>
            <span className="hint">Save these carriers as your carrier list.</span></button>
        </div>
      )}
      {cancel}
    </>
  );
}
