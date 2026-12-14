import { useEffect, useRef, useState } from "react";
import { useApp } from "../context.js";
import { api, fmt, saveText, uploadHeaders } from "../lib.js";
import { BusyButton, DropZone, Notice, PageHead, Stat, Steps } from "../components/ui.jsx";
import { CountTable } from "./CarrierListPage.jsx";

export default function CustomerListPage({ active }) {
  const { st, refresh, toast, bump } = useApp();
  const [check, setCheck] = useState(null);
  const [reading, setReading] = useState(null);
  const [one, setOne] = useState({ email: "", group: "", name: "", company: "" });
  const head = <PageHead title="Customer list" sub="Your customers, in groups. They are kept apart from carriers." />;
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
  if (!st) return head;
  const groups = st.customer_groups || [];
  const linkedGroups = new Set((link ? link.groups : []).map((g) => g.toLowerCase()));

  const afterChange = async (message) => {
    bump("customers");
    await refresh();
    toast(message);
  };
  const upload = async (file) => {
    if (!file) return;
    if (file.size > 25 * 1024 * 1024) throw new Error("That file is too big (over 25 MB).");
    setReading({ name: file.name });
    setCheck(null);
    try {
      setCheck(await api("/api/customers/upload", { method: "POST", raw: file, headers: uploadHeaders(file) }));
      setReading(null);
    } catch (e) {
      setReading({ error: e.message });
      throw e;
    }
  };

  return (
    <>
      {head}
      <div className="card">
        <h2>Your customer list</h2>
        {st.customers ? (
          <>
            <div className="stats">
              <Stat main n={st.customers.unique_emails} text="customer email addresses" />
              <Stat n={st.customers.groups} text={st.customers.groups === 1 ? "group" : "groups"} />
            </div>
            <p className="hint" style={{ marginTop: 0 }}>{`Last changed ${st.customers.updated}.`}</p>
            <details>
              <summary>See every group</summary>
              <CountTable head="Group" countHead="Customers"
                rows={groups.map((g) => [g.name + (linkedGroups.has(g.name.toLowerCase()) ? " 🔗 (from your Excel file)" : ""), g.count])} />
            </details>
          </>
        ) : <Notice kind="warn">You have no customer list yet. Add one from a file below.</Notice>}
        <div className="actions">
          <BusyButton disabled={!st.customers} onClick={async () => { const r = await api("/api/customers/download"); saveText(r.filename, r.csv); }}>
            ⬇ Download my list (opens in Excel)
          </BusyButton>
          <BusyButton disabled={!st.can_undo_customers} onClick={async () => {
            if (!window.confirm("Go back to your customer list as it was before the last change?")) return;
            const r = await api("/api/customers/undo", { method: "POST" });
            await afterChange(r.message);
          }}>↶ Undo last change</BusyButton>
        </div>
        <p className="hint">Customers are kept apart from carriers, so a carrier email never goes to a customer. Addresses that
          failed, bounced or are on the do-not-email list stay here but are always skipped when sending.</p>
      </div>

      <LinkCard link={link} afterChange={afterChange} />

      <div className="card">
        <h2>Add customers from a file</h2>
        <Steps items={["Choose your file", "Pick the sheets", "Add or replace"]} on={check ? 2 : 1} />
        <DropZone onFile={upload} accept=".xlsx,.csv,.txt,text/csv" title="Drag your customer file here, or click to choose it"
          hint="Excel (.xlsx) or CSV file. Messy is fine: every sheet is searched for email addresses." />
        <details>
          <summary>How are the customers read?</summary>
          <ul>
            <li>Every sheet with email addresses becomes a <b>group</b> named after the sheet. You can rename it before saving,
              and send to one group at a time.</li>
            <li>Columns like <b>Company</b>, <b>Name of person</b>, <b>Main contact</b> or <b>City</b> are picked up when the
              sheet has a heading row. A company written on its own row, with its address and emails on the next row, works too.</li>
            <li>A company name is kept only when it matches the email address (so an importer's name is not put on their
              forwarder's address). A contact name is kept only when the row has one address or the name matches it.</li>
            <li>Rows marked <b>DND</b>, "do not email" or "not interested" can go straight onto the do-not-email list.</li>
          </ul>
        </details>
        {reading && (reading.error ? <Notice kind="err">{reading.error}</Notice> : <Notice kind="info">{`Reading ${reading.name}…`}</Notice>)}
        {check && <CustCheck key={check.id} c={check} onDone={() => setCheck(null)} afterChange={afterChange} />}
      </div>

      <div className="card">
        <h2>Add one customer</h2>
        <div className="row">
          <label className="field grow"><span>Email</span>
            <input type="email" placeholder="john@customer.com" autoComplete="off" value={one.email}
              onChange={(e) => setOne({ ...one, email: e.target.value })} /></label>
          <label className="field grow"><span>Group</span>
            <input type="text" list="groupOptions" placeholder="e.g. Importers" autoComplete="off" value={one.group}
              onChange={(e) => setOne({ ...one, group: e.target.value })} /></label>
        </div>
        <div className="row">
          <label className="field grow"><span>Contact name <span className="opt">(optional)</span></span>
            <input type="text" placeholder="e.g. John Smith" autoComplete="off" value={one.name}
              onChange={(e) => setOne({ ...one, name: e.target.value })} /></label>
          <label className="field grow"><span>Company <span className="opt">(optional)</span></span>
            <input type="text" placeholder="e.g. ABC Imports Inc." autoComplete="off" value={one.company}
              onChange={(e) => setOne({ ...one, company: e.target.value })} /></label>
        </div>
        <BusyButton className="btn primary" busyText="Adding…" onClick={async () => {
          const r = await api("/api/customers/add-one", { method: "POST", body: one });
          setOne((o) => ({ ...o, email: "", name: "", company: "" }));
          await afterChange(r.message);
        }}>Add customer</BusyButton>
        <datalist id="groupOptions">{groups.map((g) => <option key={g.name} value={g.name} />)}</datalist>
      </div>
    </>
  );
}

// A customer Excel file on this PC that the list follows: every Save in Excel updates the linked groups
const CUSTOMER_SHEET = /custom|client|importer|shipper|consignee/i;

function LinkCard({ link, afterChange }) {
  const [path, setPath] = useState("");
  const [check, setCheck] = useState(null);
  const [reading, setReading] = useState(null);

  const readFile = async (p) => {
    setReading({ name: p });
    setCheck(null);
    try {
      setCheck(await api("/api/customers/link/read", { method: "POST", body: { path: p } }));
      setReading(null);
    } catch (e) {
      setReading({ error: e.message });
      throw e;
    }
  };
  const choose = async () => {
    const r = await api("/api/customers/link/choose", { method: "POST" });
    if (r.path) { setPath(r.path); await readFile(r.path); }
  };

  return (
    <div className="card" id="linkCard">
      <h2>{link ? "🔗 Your linked Excel file" : "Link your customer Excel file"}</h2>
      {link ? (
        <>
          <p style={{ margin: "0 0 4px" }}><b>{link.name}</b></p>
          <p className="hint" style={{ marginTop: 0 }}>{link.folder}</p>
          <p className="hint">{`Groups from it: ${link.groups.join(", ")}` + (link.customers ? ` · ${fmt(link.customers)} customers` : "") +
            (link.read_at ? ` · last read ${link.read_at} (file saved ${link.file_saved})` : "")}</p>
          {link.error && <Notice kind="err">{link.error}</Notice>}
          {link.held && <Notice kind="warn">{link.held}</Notice>}
          {link.gone.length > 0 && (
            <Notice kind="warn">{`These linked sheets are not in the file any more: ${link.gone.join(", ")}. Their groups are now empty. ` +
              "If a sheet was renamed in Excel, press Change sheets and tick it again."}</Notice>
          )}
          {!link.error && !link.held && (
            <Notice kind="ok">Following the file: press Save in Excel and these groups update here by themselves within a few
              seconds (it works while the file is open in Excel, and for files saved in OneDrive).</Notice>
          )}
          {link.unused.length > 0 && (
            <details>
              <summary>{`Other sheets in the file, not used (${link.unused.length})`}</summary>
              <p className="hint">{link.unused.join(", ")}</p>
            </details>
          )}
          <div className="actions">
            <BusyButton className="btn primary" busyText="Reading…" onClick={async () => {
              const r = await api("/api/customers/link/sync", { method: "POST" });
              await afterChange(`Read ${link.name}: ${fmt(r.linked_customers)} customers in the linked groups.`);
            }}>Read it now</BusyButton>
            <BusyButton busyText="Reading…" onClick={() => readFile(link.path)}>Change sheets</BusyButton>
            <BusyButton onClick={async () => {
              if (!window.confirm(`Stop following ${link.name}?\n\nYour customers stay on the list as they are now; they just stop updating from the file.`)) return;
              const r = await api("/api/customers/link/remove", { method: "POST" });
              setCheck(null);
              await afterChange(r.message);
            }}>Unlink</BusyButton>
          </div>
        </>
      ) : (
        <>
          <p className="hint" style={{ marginTop: 0 }}>Keep your customers in an Excel file on this PC (files in your OneDrive folder too)?
            Link it once: every time you press Save in Excel, the customer list here updates by itself. No uploading again.</p>
          <div className="actions">
            <BusyButton className="btn primary" busyText="Choose the file in the window that opened…" onClick={choose}>
              📂 Choose the Excel file on this PC
            </BusyButton>
          </div>
          <p className="hint">A Windows file window opens. If you don't see it, it may be behind this browser: press Alt+Tab.</p>
          <div className="row">
            <label className="field grow"><span>Or paste where it is saved <span className="opt">(in File Explorer: hold Shift, right-click the file, Copy as path)</span></span>
              <input type="text" placeholder={"C:\\Users\\you\\OneDrive\\Documents\\Customers.xlsx"} autoComplete="off"
                value={path} onChange={(e) => setPath(e.target.value)} /></label>
            <div style={{ paddingTop: 28 }}>
              <BusyButton busyText="Reading…" onClick={() => readFile(path)}>Use this file</BusyButton>
            </div>
          </div>
        </>
      )}
      {reading && (reading.error ? <Notice kind="err">{reading.error}</Notice> : <Notice kind="info">{`Reading ${reading.name}…`}</Notice>)}
      {check && <CustCheck key={check.id} c={check} link onDone={() => setCheck(null)} afterChange={afterChange} />}
    </div>
  );
}

// The sheets found in the uploaded (or linked) file: tick, rename, then add, replace or link
function CustCheck({ c, onDone, afterChange, link = false }) {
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
  const top = useRef(null);
  useEffect(() => { if (link) top.current?.scrollIntoView({ behavior: "smooth", block: "start" }); }, [link]);
  const set = (i, patch) => setSheets((list) => list.map((s, j) => (j === i ? { ...s, ...patch } : s)));
  const ticked = c.sheets.filter((s, i) => sheets[i].on);
  const allDnd = [...new Set(c.sheets.flatMap((s) => s.dnd))];

  const apply = (mode) => guard(async () => {
    const body = sheets.map((s) => ({ ...s, group: s.group.trim() }));
    if (!body.some((s) => s.on)) { toast("Tick at least one sheet.", true); return; }
    if (mode === "replace" && c.current &&
      !window.confirm(`Replace your whole customer list (${fmt(c.current)} addresses) with the ticked sheets?\n\nYou can undo this with "Undo last change".`)) return;
    const res = await api("/api/customers/apply", { method: "POST", body: { id: c.id, mode, sheets: body, add_dnd: addDnd } });
    onDone();
    await afterChange(`Customer list ${mode === "add" ? "updated" : "saved"}: ${fmt(res.unique_emails)} addresses in ${fmt(res.groups)} group${res.groups === 1 ? "" : "s"}.` +
      (res.dnd_added ? ` ${fmt(res.dnd_added)} added to the do-not-email list.` : ""));
  });

  return (
    <>
      <h3 style={{ marginTop: 16 }} ref={top}>{`What we found in ${c.filename}`}</h3>
      <p className="hint">Tick the sheets that hold customers. Each ticked sheet becomes a group; you can rename it here.
        Sheets that look risky are left unticked: read the note before ticking them.</p>
      <div className="tablewrap" style={{ maxHeight: 520 }}>
        <table>
          <thead>
            <tr>{["Use", "Group name", "Emails", "New", "With company", "With contact name", "Notes"].map((t, i) => (
              <th key={t} className={i >= 2 && i <= 5 ? "num" : ""}>{t}</th>
            ))}</tr>
          </thead>
          <tbody>
            {c.sheets.map((s, i) => (
              <tr key={s.sheet}>
                <td><input type="checkbox" checked={sheets[i].on} onChange={(e) => set(i, { on: e.target.checked })} /></td>
                <td style={{ minWidth: 180 }}>
                  <input type="text" maxLength={60} value={sheets[i].group} onChange={(e) => set(i, { group: e.target.value })} />
                  <div className="hint">{`Sheet "${s.sheet}"`}</div>
                </td>
                <td className="num">{fmt(s.emails)}</td>
                <td className="num">{fmt(s.new)}</td>
                <td className="num">{fmt(s.with_company)}</td>
                <td className="num">{fmt(s.with_name)}</td>
                <td>
                  {s.warnings.map((w) => <div key={w} className="notice warn" style={{ margin: "0 0 4px", padding: "4px 8px" }}>{w}</div>)}
                  {s.dnd.length > 0 && <div className="hint" style={{ margin: 0 }}>{`${s.dnd.length} marked DND / not interested`}</div>}
                  {s.skipped_later > 0 && <div className="hint" style={{ margin: 0 }}>{`${fmt(s.skipped_later)} on the do-not-email or bounced list (skipped when sending)`}</div>}
                  <details style={{ margin: "2px 0 0" }}>
                    <summary>Examples</summary>
                    <div className="hint">{s.sample.map((r, k) => <div key={k}>{[r.email, r.name, r.company, r.city].filter(Boolean).join(" · ")}</div>)}</div>
                  </details>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {c.skipped.length > 0 && <p className="hint">{`Sheets with no email addresses (left out): ${c.skipped.join(", ")}.`}</p>}
      {allDnd.length > 0 && (
        <Notice kind="info">
          <label className="chip" style={{ background: "#fff" }}>
            <input type="checkbox" checked={addDnd} onChange={(e) => setAddDnd(e.target.checked)} />
            {` Put the addresses marked DND or "not interested" in the ticked sheets on the do-not-email list`}
          </label>
          <div className="hint">{allDnd.join(", ")}</div>
        </Notice>
      )}
      <p style={{ fontWeight: 600 }}>
        {ticked.length ? `Ticked: ${ticked.length} sheet${ticked.length === 1 ? "" : "s"}, up to ${fmt(ticked.reduce((n, s) => n + s.emails, 0))} addresses.`
          : "Tick at least one sheet."}
      </p>
      {link ? (() => {
        const ours = new Set((st.customer_link ? st.customer_link.groups : []).map((g) => g.toLowerCase()));
        const replaced = (st.customer_groups || []).map((g) => g.name)
          .filter((n) => !ours.has(n.toLowerCase()) && sheets.some((s) => s.on && s.group.trim().toLowerCase() === n.toLowerCase()));
        const names = replaced.map((n) => `"${n}"`).join(", ");
        // no pop-up here: a browser told to block this page's pop-ups cancels it without a word
        const doLink = async () => {
          const body = sheets.map((s) => ({ ...s, group: s.group.trim() }));
          if (!body.some((s) => s.on)) { setLinkErr("Tick at least one sheet first."); return; }
          if (replaced.length && !okReplace) { setLinkErr(`Tick the yellow box above first, to say ${names} may be replaced.`); return; }
          setLinking(true);
          setLinkErr("");
          try {
            const r = await api("/api/customers/link/apply", { method: "POST", body: { id: c.id, sheets: body, add_dnd: addDnd } });
            onDone();
            await afterChange(`Linked ${c.filename}: ${fmt(r.linked_customers)} customers in ${r.link.groups.length} group${r.link.groups.length === 1 ? "" : "s"} now follow the file.` +
              (r.dnd_added ? ` ${fmt(r.dnd_added)} added to the do-not-email list.` : ""));
          } catch (e) {
            setLinkErr(e.message);
            toast(e.message, true);
          } finally {
            setLinking(false);
          }
        };
        return (
          <>
            {replaced.length > 0 && (
              <Notice kind="warn">
                <label className="chip" style={{ background: "#fff" }}>
                  <input type="checkbox" id="okReplace" checked={okReplace} onChange={(e) => { setOkReplace(e.target.checked); setLinkErr(""); }} />
                  {` Yes, replace my group${replaced.length === 1 ? "" : "s"} ${names} with what the file has`}
                </label>
                <div className="hint">From now on it follows the file. You can go back with "Undo last change".</div>
              </Notice>
            )}
            <div className="choice">
              <button type="button" id="linkBtn" disabled={linking} onClick={doLink}>
                <b>{linking ? "⏳ Linking… reading your file (this takes a few seconds)" : "🔗 Link this file"}</b>
                <span className="hint">The ticked sheets become groups that update every time you press Save in Excel. Your other groups stay as they are.</span>
              </button>
            </div>
            {linkErr && <Notice kind="err">{linkErr}</Notice>}
          </>
        );
      })() : c.current ? (
        <div className="choice">
          <button type="button" onClick={apply("add")}><b>➕ Add to my customer list</b>
            <span className="hint">Keeps everyone already on your list and adds the ticked sheets.</span></button>
          <button type="button" className="danger" onClick={apply("replace")}><b>🔄 Replace my whole customer list</b>
            <span className="hint">{`Your current list (${fmt(c.current)} addresses) is swapped for the ticked sheets. You can undo it.`}</span></button>
        </div>
      ) : (
        <div className="choice">
          <button type="button" onClick={apply("replace")}><b>✔ Save as my customer list</b>
            <span className="hint">Save the ticked sheets as your customer list.</span></button>
        </div>
      )}
      <button className="btn small" type="button" onClick={onDone}>Cancel</button>
    </>
  );
}
