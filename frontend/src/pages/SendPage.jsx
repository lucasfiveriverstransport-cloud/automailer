import { useCallback, useEffect, useRef, useState } from "react";
import { useApp } from "../context.js";
import { LANES, api, fmt, lastValues, nounFor, uploadHeaders } from "../lib.js";
import { BusyButton, FileChip, PageHead } from "../components/ui.jsx";
import { RepeatIcon, TruckIcon, UsersIcon } from "../components/Icons.jsx";
import JobCard from "./JobCard.jsx";
import PreviewCard from "./PreviewCard.jsx";

// examples and suggestions for common shipment details (any other name just gets a plain box)
const FIELD_HELP = {
  shipment_type: { ph: "e.g. Import", list: ["Import", "Export", "Legal Weight", "Overweight", "Hazmat", "Reefer", "Transload"] },
  delivery: { ph: "City, State (and ZIP), e.g. Atlanta, GA 30336" },
  equipment: { ph: "e.g. 40' HC", list: ["20' STD", "40' STD", "40' HC", "45' HC", "20' Reefer", "40' Reefer",
    "20' Flat rack", "40' Flat rack", "40' Open top", "53' Dry van"] },
  commodity: { ph: "e.g. Furniture, non-haz" },
  weight: { ph: "e.g. 42,000 lbs" },
  containers: { ph: "e.g. 3 x 40' HC" },
  ready_date: { ph: "e.g. Mon 12/8" }, pickup_date: { ph: "e.g. today, or Mon 12/8" },
  reply_by: { ph: "e.g. 3 PM today" },
  notes: { ph: "Anything else the carrier should know" },
};

// High importance (Outlook's red !). On for customers to start with, off for carriers; your last choice for
// carriers, customers and follow-ups of each is remembered on this computer.
const IMP_KEY = "cm_high_importance";
const IMP_START = { carriers: false, customers: true, fu_carriers: false, fu_customers: true };
function loadImpChoice() {
  try {
    const v = JSON.parse(localStorage.getItem(IMP_KEY) || "{}");
    return v && typeof v === "object" ? v : {};
  } catch { return {}; }
}
const MAX_BCC = 50;

const AUDIENCES = [
  ["carriers", "Carriers", "At a port, by service", TruckIcon],
  ["customers", "Customers", "From your customer list, by group", UsersIcon],
  ["follow_up", "Follow-up", "Everyone from an earlier send who has not replied", RepeatIcon],
];

export default function SendPage() {
  const { st, jobs, toast, guard, signals, sendRequest, openTemplate, showTab, scrollToId } = useApp();
  const [audience, setAudience] = useState("carriers");
  const [portSearch, setPortSearch] = useState("");
  const [port, setPort] = useState("");
  const [portInfo, setPortInfo] = useState(null);       // services at the chosen port
  const [svcOn, setSvcOn] = useState(() => new Set());
  const [groupsOn, setGroupsOn] = useState(() => new Set());
  const [campaigns, setCampaigns] = useState(null);     // earlier sends, for follow-ups
  const [fuCampaign, setFuCampaign] = useState("");
  const [fuDays, setFuDays] = useState("3");
  const [fuSkip, setFuSkip] = useState(true);
  const [template, setTemplate] = useState("");
  const [tplInfo, setTplInfo] = useState(null);         // the chosen template's boxes and files
  const [values, setValues] = useState({});             // what was typed in the shipment detail boxes
  const [sig, setSig] = useState({ touched: false, on: true });
  const [attachments, setAttachments] = useState([]);
  const [campaign, setCampaign] = useState("");
  const [limit, setLimit] = useState("");
  const [resend, setResend] = useState(false);
  const [impChoice, setImpChoice] = useState(loadImpChoice);  // { carriers: true/false, ... } once you change it
  const [bccOn, setBccOn] = useState(false);            // carriers: groups in BCC instead of one email each
  const [bccSize, setBccSize] = useState("20");
  const [preview, setPreview] = useState(null);         // { data, req } once Preview was pressed
  const [hiddenJobs, setHiddenJobs] = useState({});
  const attachInput = useRef(null);
  const campaignsRef = useRef([]);                      // the same list, for the moment right after it was loaded

  const templates = st ? st.templates : [];
  const ports = st ? st.ports : [];
  const groups = (st && st.customer_groups) || [];
  const sigOn = st && st.has_signature ? (sig.touched ? sig.on : true) : false;
  const services = portInfo && portInfo.forPort === port ? portInfo.services : [];
  const q = portSearch.trim().toLowerCase();
  const shownPorts = ports.filter((p) => p.name.toLowerCase().includes(q));
  const fields = tplInfo ? [...tplInfo.fields].sort((a, b) => a.optional - b.optional) : [];
  const fuInfo = (campaigns || []).find((c) => c.campaign === fuCampaign);
  const fuToCustomers = fuInfo ? (fuInfo.to_customers ?? /^customer/i.test(fuInfo.campaign)) : false;
  const impKey = audience === "follow_up" ? (fuToCustomers ? "fu_customers" : "fu_carriers") : audience;
  const high = impChoice[impKey] ?? IMP_START[impKey];
  const importance = high ? "high" : "normal";
  const setHigh = (on) => setImpChoice((prev) => {
    const next = { ...prev, [impKey]: on };
    try { localStorage.setItem(IMP_KEY, JSON.stringify(next)); } catch { /* private window: just not remembered */ }
    return next;
  });
  const impWho = audience === "customers" ? "customer emails" : audience === "carriers" ? "carrier emails"
    : `follow-ups to ${fuToCustomers ? "customers" : "carriers"}`;

  // the template list: keep the choice if it still exists, else rate_request, else the first one
  useEffect(() => {
    if (!templates.length) { if (template) setTemplate(""); return; }
    if (!templates.includes(template)) setTemplate(templates.includes("rate_request") ? "rate_request" : templates[0]);
  }, [templates.join("|")]); // eslint-disable-line react-hooks/exhaustive-deps

  // the chosen template's shipment detail boxes and files
  useEffect(() => {
    if (!template) { setTplInfo(null); return undefined; }
    let live = true;
    api(`/api/template?name=${encodeURIComponent(template)}`)
      .then((t) => { if (live) setTplInfo(t); })
      .catch((e) => toast(e.message, true));
    return () => { live = false; };
  }, [template, signals.templates, toast]);

  // typing in the port search picks the port when only one is left, and drops a choice that is filtered out
  useEffect(() => {
    if (shownPorts.length === 1 && port !== shownPorts[0].name) setPort(shownPorts[0].name);
    else if (port && !shownPorts.some((p) => p.name === port)) setPort("");
  }, [q, ports]); // eslint-disable-line react-hooks/exhaustive-deps

  // the services at the chosen port, all ticked to start with
  useEffect(() => {
    if (!port) { setPortInfo(null); return undefined; }
    let live = true;
    api(`/api/services?port=${encodeURIComponent(port)}`)
      .then((d) => {
        if (!live) return;
        setPortInfo({ ...d, forPort: port });
        setSvcOn(new Set(d.services.map((s) => s.name)));
      })
      .catch((e) => toast(e.message, true));
    return () => { live = false; };
  }, [port, signals.list, toast]);

  const loadCampaigns = useCallback(async (force = false, want = null) => {
    let list = campaigns;
    if (!list || force) {
      list = (await api("/api/campaigns")).campaigns;
      setCampaigns(list);
      campaignsRef.current = list;
    }
    let c = want ?? fuCampaign;
    if (!list.some((x) => x.campaign === c)) c = list.length ? list[0].campaign : "";
    setFuCampaign(c);
    return c;
  }, [campaigns, fuCampaign]);

  const pickFollowTemplate = (c) => {
    const info = campaignsRef.current.find((x) => x.campaign === c);
    const want = (info?.to_customers ?? /^customer/i.test(c)) ? "customer_follow_up" : "follow_up";
    if (templates.includes(want)) setTemplate(want);
  };

  const chooseAudience = guard(async (aud) => {
    setAudience(aud);
    const pick = (n) => { if (templates.includes(n)) setTemplate(n); };
    if (aud === "customers") pick("customer_intro");
    if (aud === "carriers") pick("rate_request");
    if (aud === "follow_up") pickFollowTemplate(await loadCampaigns());
  });

  // a send just finished: it can now be followed up
  useEffect(() => {
    if (!signals.campaigns) return;
    setCampaigns(null);
    if (audience === "follow_up") loadCampaigns(true).catch(() => {});
  }, [signals.campaigns]); // eslint-disable-line react-hooks/exhaustive-deps

  // "Follow up" pressed on the History tab
  useEffect(() => {
    if (!sendRequest) return;
    setAudience("follow_up");
    loadCampaigns(true, sendRequest.campaign).then(pickFollowTemplate).catch((e) => toast(e.message, true));
  }, [sendRequest]); // eslint-disable-line react-hooks/exhaustive-deps

  // any change to the form makes the last preview out of date
  const formKey = JSON.stringify([audience, port, [...svcOn], [...groupsOn], fuCampaign, fuDays, fuSkip, template, values,
    sigOn, attachments.map((a) => a.id), campaign, limit, resend, importance, bccOn, bccSize, signals.preview, signals.list, signals.customers, signals.templates]);
  useEffect(() => { setPreview(null); }, [formKey]);

  function currentRequest() {
    let who;
    if (audience === "carriers") {
      if (!port) throw new Error("Choose a port first.");
      const names = services.map((s) => s.name);
      const checked = names.filter((n) => svcOn.has(n));
      if (!checked.length) throw new Error("Tick at least one service.");
      who = { port, services: checked.length === names.length ? [] : checked };
    } else if (audience === "customers") {
      const chosen = groups.map((g) => g.name).filter((n) => groupsOn.has(n));
      if (!chosen.length) throw new Error("Tick at least one customer group.");
      who = { groups: chosen };
    } else {
      if (!fuCampaign) throw new Error("Choose the earlier send to follow up.");
      who = { follow_up: { campaign: fuCampaign, days: Number(fuDays || 0), skip_replied: fuSkip } };
    }
    if (!template) throw new Error("Choose an email template.");
    let bcc = 0;
    if (audience === "carriers" && bccOn) {
      bcc = Number(bccSize);
      if (!Number.isInteger(bcc) || bcc < 2 || bcc > MAX_BCC) throw new Error(`A BCC group must have between 2 and ${MAX_BCC} carriers.`);
    }
    const vals = {};
    for (const f of fields) vals[f.name] = (values[f.name] || "").trim();
    const lim = limit.trim();
    return { audience, ...who, template, values: vals, signature: sigOn, campaign: campaign.trim(), resend,
      limit: lim === "" ? null : Number(lim), attachments: attachments.map((a) => a.id), importance, bcc };
  }

  const doPreview = async () => {
    const req = currentRequest();
    const data = await api("/api/preview", { method: "POST", body: req });
    setPreview({ data, req, n: Date.now() });
    scrollToId("previewCard");
  };

  const addAttachments = guard(async (files) => {
    let list = attachments;
    for (const file of files) {
      const used = list.reduce((n, a) => n + a.size, 0);
      if (!file.size) { toast(`${file.name} is empty.`, true); continue; }
      if (used + file.size > 3 * 1024 * 1024) { toast(`${file.name} is too big: attachments must add up to 3 MB or less.`, true); continue; }
      const a = await api("/api/attachment", { method: "POST", raw: file, headers: uploadHeaders(file) });
      list = [...list, a];
      setAttachments(list);
    }
  });

  const fillLast = () => {
    const last = lastValues();
    const found = Object.fromEntries(fields.filter((f) => last[f.name]).map((f) => [f.name, last[f.name]]));
    setValues((v) => ({ ...v, ...found }));
    toast(Object.keys(found).length ? "Filled in from the last shipment. Check them before you preview." : "No saved shipment details yet.");
  };

  const toggle = (set, setter, name, on) => setter(() => { const s = new Set(set); if (on) s.add(name); else s.delete(name); return s; });

  let portHint = "Click a port in the list.";
  if (st && !ports.length) portHint = (
    <>{st.list_error || "No ports found. "}<button className="btn link" type="button" onClick={() => showTab("list")}> Add your carriers</button></>
  );
  else if (portInfo && portInfo.forPort === port) portHint = `${portInfo.port}: ${fmt(portInfo.unique)} carriers (unique email addresses).`;

  return (
    <>
      <PageHead title="Send emails" sub="Choose who gets it and what it says, then preview. Nothing is sent until you confirm." />
      {Object.keys(LANES).map((lane) => {
        const job = jobs[lane];
        const hidden = job && !job.running && hiddenJobs[lane] === job.id;
        return <JobCard key={lane} lane={lane} job={hidden ? null : job} onHide={() => setHiddenJobs((h) => ({ ...h, [lane]: job.id }))} />;
      })}

      <div className="send-grid">
        <div className="send-main">
          {/* ---------------- 1. who */}
          <div className="card" id="sendForm">
            <h2 className="card-title"><span className="step">1</span>Who should get the email?</h2>
            <div className="audience" id="audience">
              {AUDIENCES.map(([value, title, hint, Icon]) => (
                <label key={value}>
                  <input type="radio" name="aud" value={value} checked={audience === value} onChange={() => chooseAudience(value)} />
                  <span className="ico"><Icon className="" /></span>
                  <b>{title}</b><span className="hint">{hint}</span>
                </label>
              ))}
            </div>

            {audience === "customers" && (
              <div className="field"><span>Customer groups</span>
                <div className="chips" id="groupChips">
                  {groups.length ? groups.map((g) => (
                    <label className="chip" key={g.name}>
                      <input type="checkbox" value={g.name} checked={groupsOn.has(g.name)}
                        onChange={(e) => toggle(groupsOn, setGroupsOn, g.name, e.target.checked)} />
                      {g.name}<span className="n">{fmt(g.count)}</span>
                    </label>
                  )) : (
                    <span className="empty">{(st && st.customers_error) || "No customers yet. "}
                      <button className="btn link" type="button" onClick={() => showTab("customers")}> Add your customers</button></span>
                  )}
                </div>
                {groups.length > 0 && (
                  <div className="actions">
                    <button className="btn small" type="button" onClick={() => setGroupsOn(new Set(groups.map((g) => g.name)))}>Select all</button>
                    <button className="btn small" type="button" onClick={() => setGroupsOn(new Set())}>Clear</button>
                  </div>
                )}
                <p className="hint">A customer in several ticked groups still gets just one email.</p>
              </div>
            )}

            {audience === "follow_up" && (
              <>
                <div className="row">
                  <label className="field grow" style={{ flexBasis: 420 }}><span>Follow up on this earlier send</span>
                    <select id="fuCampaign" value={fuCampaign}
                      onChange={(e) => { setFuCampaign(e.target.value); pickFollowTemplate(e.target.value); }}>
                      {campaigns && campaigns.length ? campaigns.map((c) => (
                        <option key={c.campaign} value={c.campaign}>{campaignLabel(c)}</option>
                      )) : <option value="">{campaigns ? "Nothing has been sent yet" : "Loading…"}</option>}
                    </select>
                  </label>
                  <label className="field" style={{ width: 190 }}><span>Wait at least (days)</span>
                    <input type="number" min="0" max="365" value={fuDays} onChange={(e) => setFuDays(e.target.value)} />
                  </label>
                </div>
                <div className="field">
                  <label className="chip"><input type="checkbox" checked={fuSkip} onChange={(e) => setFuSkip(e.target.checked)} />
                    {" Skip anyone who replied (or whose company replied)"}</label>
                  <p className="hint">{followHint(st, fuSkip)}</p>
                </div>
              </>
            )}

            {audience === "carriers" && (
              <div className="row" id="audCarriers">
                <div className="grow">
                  <label className="field" style={{ marginBottom: 8 }}><span>Port</span>
                    <input type="text" id="portSearch" placeholder="Type to find a port, e.g. Savannah" autoComplete="off"
                      value={portSearch} onChange={(e) => setPortSearch(e.target.value)} />
                  </label>
                  <select id="portSelect" size={7} aria-label="Port" value={port} onChange={(e) => setPort(e.target.value)}>
                    {shownPorts.map((p) => <option key={p.name} value={p.name}>{`${p.name}  (${fmt(p.count)})`}</option>)}
                  </select>
                  <p className="hint" id="portHint">{portHint}</p>
                </div>
                <div className="grow">
                  <div className="field"><span>Services at this port</span>
                    <div className="chips" id="services">
                      {services.length ? services.map((s) => (
                        <label className="chip" key={s.name}>
                          <input type="checkbox" value={s.name} checked={svcOn.has(s.name)}
                            onChange={(e) => toggle(svcOn, setSvcOn, s.name, e.target.checked)} />
                          {s.name}<span className="n">{fmt(s.count)}</span>
                        </label>
                      )) : <span className="empty">Choose a port first.</span>}
                    </div>
                    {services.length > 0 && (
                      <div className="actions">
                        <button className="btn small" type="button" onClick={() => setSvcOn(new Set(services.map((s) => s.name)))}>Select all</button>
                        <button className="btn small" type="button" onClick={() => setSvcOn(new Set())}>Clear</button>
                      </div>
                    )}
                    <p className="hint">A carrier listed under several ticked services still gets just one email.</p>
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* ---------------- 2. message */}
          <div className="card">
            <h2 className="card-title"><span className="step">2</span>What should it say?</h2>
            <div className="row">
              <label className="field grow"><span>Email template</span>
                <select id="tplSelect" value={template} onChange={(e) => setTemplate(e.target.value)}>
                  {templates.map((t) => <option key={t} value={t}>{t}</option>)}
                </select>
              </label>
              <div className="grow" style={{ paddingTop: 28 }}>
                <button className="btn" type="button" onClick={() => template && openTemplate(template)}>Edit this template</button>
              </div>
            </div>
            {fields.length > 0 && (
              <div className="subcard" id="fieldsBox">
                <div className="actions" style={{ justifyContent: "space-between", margin: "0 0 10px" }}>
                  <h3>Shipment details</h3>
                  <button className="btn link" type="button" onClick={fillLast}>Fill in the last shipment's details</button>
                </div>
                <div className="fields-grid" id="fieldsGrid">
                  {fields.map((f) => {
                    const help = FIELD_HELP[f.name] || {};
                    const listId = help.list ? "fl_" + f.name : undefined;
                    return (
                      <label className="field" key={f.name}>
                        <span>{f.label}{f.optional && <span className="opt"> (optional)</span>}</span>
                        <input type="text" data-field={f.name} autoComplete="off" list={listId}
                          placeholder={help.ph || (f.optional ? "Leave empty to skip" : "")}
                          value={values[f.name] || ""} onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))} />
                        {listId && <datalist id={listId}>{help.list.map((v) => <option key={v} value={v} />)}</datalist>}
                      </label>
                    );
                  })}
                </div>
              </div>
            )}
            <div className="field" style={{ marginBottom: 0 }}>
              <div className="chips">
                <label className="chip">
                  <input type="checkbox" id="sigCheck" checked={sigOn} disabled={!st || !st.has_signature}
                    onChange={(e) => setSig({ touched: true, on: e.target.checked })} />
                  {" Add my signature"}
                </label>
                <label className={"chip imp-chip" + (high ? " on" : "")} title="Outlook shows a red ! next to emails marked High importance">
                  <input type="checkbox" id="impCheck" checked={high} onChange={(e) => setHigh(e.target.checked)} />
                  <span className="imp-bang" aria-hidden="true">!</span>
                  High importance
                </label>
              </div>
              {st && !st.has_signature && <p className="hint">No signature yet. Set one up under Templates &amp; signature, then My signature.</p>}
              <p className="hint" id="impHint">{high
                ? `Outlook shows a red ! next to it. This choice is remembered for ${impWho}.`
                : `Sent as a normal email. Tick High importance to show a red ! in Outlook. This choice is remembered for ${impWho}.`}</p>
            </div>
          </div>

          {/* ---------------- 3. attachments and options */}
          <div className="card">
            <h2 className="card-title"><span className="step">3</span>Attachments and options <span className="opt">(optional)</span></h2>
            <div className="field">
              {tplInfo && tplInfo.files.length > 0 && (
                <p className="hint" style={{ margin: "0 0 8px" }}>{`Always attached with this template: ${tplInfo.files.map((f) => f.name).join(", ")}`}</p>
              )}
              <div className="chips">
                {attachments.map((a) => (
                  <FileChip key={a.id} name={a.name} size={a.size} onRemove={async () => {
                    await api("/api/attachment/remove", { method: "POST", body: { id: a.id } });
                    setAttachments((list) => list.filter((x) => x.id !== a.id));
                  }} />
                ))}
              </div>
              <div className="actions">
                <button className="btn small" type="button" onClick={() => attachInput.current.click()}>+ Attach a file to this send</button>
                <span className="hint" style={{ margin: 0 }}>Files and pictures together: up to 3 MB per email.</span>
              </div>
              <input type="file" multiple className="hidden" ref={attachInput}
                onChange={(e) => { const files = [...e.target.files]; e.target.value = ""; addAttachments(files); }} />
            </div>
            {audience === "carriers" && (
              <div className="field" id="bccChoice">
                <span className="field-label">How to send</span>
                <div className="chips">
                  <label className="chip">
                    <input type="radio" name="bccMode" checked={!bccOn} onChange={() => setBccOn(false)} />
                    One email per carrier
                  </label>
                  <label className="chip">
                    <input type="radio" name="bccMode" checked={bccOn} onChange={() => setBccOn(true)} />
                    {"Groups in BCC of "}
                    <input type="number" className="mini" min="2" max={MAX_BCC} value={bccSize} aria-label="Carriers per BCC email"
                      onChange={(e) => { setBccSize(e.target.value); setBccOn(true); }} />
                  </label>
                </div>
                <p className="hint">{bccOn
                  ? `Each email goes to you, with up to ${bccSize || "?"} carriers hidden in BCC: they cannot see each other. ` +
                    "Everyone in a group gets the same email, so it cannot greet a carrier by name. Fewer emails go out, " +
                    "but they look less personal and are a little more likely to land in spam."
                  : "Each carrier gets their own email, greeted by name. Best for replies."}</p>
                {bccOn && (
                  <p className="hint"><b>Your Inbox copy will not show the carriers.</b> Email hides BCC names from everyone who
                    receives it, including you. To see who got it, open the same email in <b>Sent Items</b> and look at the Bcc line.</p>
                )}
              </div>
            )}
            <details>
              <summary>More options</summary>
              <div className="row" style={{ marginTop: 12 }}>
                <label className="field grow"><span>Campaign name (optional)</span>
                  <input type="text" placeholder="Empty = template + port + shipment details" value={campaign} onChange={(e) => setCampaign(e.target.value)} />
                  <p className="hint">Carriers already emailed in the same campaign are skipped, so sending the same shipment
                    again just continues where it stopped. A different shipment starts a new campaign automatically.</p>
                </label>
                <label className="field grow"><span>Most emails this time (optional)</span>
                  <input type="number" min="1" placeholder="Empty = up to today's limit" value={limit} onChange={(e) => setLimit(e.target.value)} />
                </label>
              </div>
              <div className="field">
                <label className="chip"><input type="checkbox" checked={resend} onChange={(e) => setResend(e.target.checked)} />
                  {` Send again to ${nounFor(audience, 2)} already emailed in this campaign`}</label>
                <p className="hint">Tick this only when you mean to email them a second time. The do-not-email list and
                  today's limit still apply.</p>
              </div>
            </details>
          </div>
        </div>

        <aside className="card summary" aria-label="Your send">
          <h2>Your send</h2>
          <Summary st={st} audience={audience} port={port} services={services} svcOn={svcOn} groups={groups} groupsOn={groupsOn}
            fuCampaign={fuCampaign} fuDays={fuDays} fuSkip={fuSkip} template={template} fields={fields} values={values}
            sigOn={sigOn} files={attachments.length + (tplInfo ? tplInfo.files.length : 0)} campaign={campaign} limit={limit} resend={resend}
            importance={importance} bcc={audience === "carriers" && bccOn ? bccSize : ""} />
          <BusyButton className="btn primary big block" id="previewBtn" onClick={doPreview}>Preview</BusyButton>
          <p className="hint">Nothing is sent yet. You check the numbers and a sample email first.</p>
        </aside>
      </div>

      {preview && st && (
        <PreviewCard key={preview.n} preview={preview} skipReplied={fuSkip}
          onSent={(lane) => {
            setPreview(null);
            setHiddenJobs((h) => ({ ...h, [lane]: null }));
            scrollToId("jobCard-" + lane);
          }} />
      )}
    </>
  );
}

function campaignLabel(c) {
  const day = (ts) => ts.replace("T", " ").slice(0, 10);
  return `${c.campaign}  (${fmt(c.sent)} emailed, ${day(c.first)}${day(c.last) !== day(c.first) ? " to " + day(c.last) : ""})`;
}

function followHint(st, skip) {
  if (!st) return "";
  if (!skip) return "Everyone from that send gets the follow-up, even people who already replied.";
  if (st.provider !== "microsoft") return "Spotting replies works with Microsoft 365 only. With Google, people who replied " +
    "will get the follow-up too, so check the address list on the next step.";
  if (!st.can_read_mail) return "Carrier Mailer cannot see replies yet: on the Bounced & do-not-email tab, click " +
    "\"Allow reading bounce notices\" (one time). Until then, people who replied will get the follow-up too.";
  return `Replies are checked every 20 minutes while Carrier Mailer is open${st.replies_checked ? ` (last: ${st.replies_checked})` : ""}. ` +
    "Click Check now on the Bounced & do-not-email tab for the latest.";
}

// "Your send": what the form adds up to, beside it
function Summary({ st, audience, port, services, svcOn, groups, groupsOn, fuCampaign, fuDays, fuSkip, template, fields,
  values, sigOn, files, campaign, limit, resend, importance, bcc }) {
  const rows = [];
  const row = (state, name, text) => rows.push(
    <div className={"sum-row " + state} key={name}>
      <span className="ic">{state === "ok" ? "✓" : state === "warn" ? "!" : ""}</span>
      <div><dt>{name}</dt><dd>{text}</dd></div>
    </div>,
  );
  if (audience === "carriers") {
    const info = port && st ? st.ports.find((p) => p.name === port) : null;
    row(port ? "ok" : "todo", "Who", port ? `Carriers at ${port}${info ? ` (up to ${fmt(info.count)})` : ""}` : "Carriers: choose a port");
    if (port && services.length) {
      const on = services.map((s) => s.name).filter((n) => svcOn.has(n));
      row(on.length ? "ok" : "warn", "Services", !on.length ? "Tick at least one service"
        : on.length === services.length ? `All ${services.length} service${services.length === 1 ? "" : "s"}` : on.join(", "));
    }
  } else if (audience === "customers") {
    const chosen = groups.filter((g) => groupsOn.has(g.name));
    const n = chosen.reduce((a, g) => a + g.count, 0);
    row(chosen.length ? "ok" : "todo", "Who", chosen.length ? `Customers in ${chosen.map((g) => g.name).join(", ")} (up to ${fmt(n)})` : "Customers: tick a group");
  } else {
    row(fuCampaign ? "ok" : "todo", "Who", fuCampaign ? `Follow-up of "${fuCampaign}"` : "Follow-up: choose an earlier send");
    if (fuCampaign) row("ok", "Wait", `At least ${fmt(Number(fuDays || 0))} days` + (fuSkip ? ", skipping anyone who replied" : ""));
  }
  row(template ? "ok" : "todo", "Template", template || "Choose a template");
  if (fields.length) {
    const empty = fields.filter((f) => !f.optional && !(values[f.name] || "").trim()).length;
    const filled = fields.filter((f) => (values[f.name] || "").trim()).length;
    row(empty ? "warn" : "ok", "Shipment details", empty ? `${empty} still to fill in` : `${filled} of ${fields.length} filled in`);
  }
  const noSig = st && !st.has_signature;
  row(sigOn || !noSig ? "ok" : "todo", "Signature", sigOn ? "Added" : noSig ? "Not set up yet" : "Left off");
  row("ok", "Attachments", files ? `${files} file${files === 1 ? "" : "s"}` : "None");
  if (audience === "carriers") row("ok", "How", bcc ? `BCC groups of ${bcc}` : "One email per carrier");
  row("ok", "Importance", importance === "high" ? "! High importance" : "Normal");
  const extra = [];
  if (campaign.trim()) extra.push(`campaign "${campaign.trim()}"`);
  if (limit.trim()) extra.push(`at most ${limit.trim()} emails`);
  if (resend) extra.push(`sending again to ${nounFor(audience, 2)} already emailed`);
  if (extra.length) row(resend ? "warn" : "ok", "Options", extra.join("; "));
  return <dl className="sum" id="sumList">{rows}</dl>;
}
