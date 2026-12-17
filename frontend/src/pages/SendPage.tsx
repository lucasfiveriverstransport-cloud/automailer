import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { cn } from "cn";
import { ArrowRight, Building2, CircleAlert, FileSpreadsheet, History, PenLine, Plus, Repeat, Truck, type LucideIcon } from "lucide-react";
import { BusyButton, Combobox, Field, FileChip, Hint, More, PageHeader, Panel, SwitchRow, TextField, TickChip } from "../components/shared";
import { Button } from "../components/ui/button";
import { Checkbox } from "../components/ui/checkbox";
import { Input } from "../components/ui/input";
import { RadioGroup, RadioGroupItem } from "../components/ui/radio-group";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "../components/ui/select";
import { Tabs, TabsList, TabsTrigger } from "../components/ui/tabs";
import { useApp } from "../context";
import { LANE_NAMES, api, errorText, fmt, label, lastValues, nounFor, plural, post, remember, remembered, uploadFile, when } from "../lib/api";
import { chomuHandler, getPending, onChomu, runChomu, setPending, until, type ChomuAction, type ChomuHandler, type Pending } from "../lib/chomu";
import { FILLED, fieldQuestion, getLang } from "../lib/lang";
import type { AppState, Attachment, Audience, Campaign, Count, Importance, Lane, PreviewData, SendRequest, TemplateInfo } from "../lib/types";
import JobCard from "./JobCard";
import PreviewCard from "./PreviewCard";

// examples and suggestions for common shipment details (any other name just gets a plain box)
const FIELD_HELP: Record<string, { ph?: string; list?: string[]; wide?: boolean }> = {
  shipment_type: { ph: "e.g. Import", list: ["Import", "Export", "Legal Weight", "Overweight", "Hazmat", "Reefer", "Transload"] },
  delivery: { ph: "City, State and ZIP, e.g. Atlanta, GA 30336" },
  equipment: { ph: "e.g. 40' HC", list: ["20' STD", "40' STD", "40' HC", "45' HC", "20' Reefer", "40' Reefer",
    "20' Flat rack", "40' Flat rack", "40' Open top", "53' Dry van"] },
  commodity: { ph: "e.g. Furniture, non-haz" },
  weight: { ph: "e.g. 42,000 lbs" },
  containers: { ph: "e.g. 3 x 40' HC" },
  ready_date: { ph: "e.g. Mon 12/8" }, pickup_date: { ph: "e.g. today, or Mon 12/8" },
  reply_by: { ph: "e.g. 3 PM today" },
  notes: { ph: "Anything else the carrier should know", wide: true },
};

// High importance (Outlook's red !). On for customers to start with, off for carriers; your last choice for
// carriers, customers and follow-ups of each is remembered on this computer.
const IMP_KEY = "cm_high_importance";
const IMP_START: Record<string, boolean> = { carriers: false, customers: true, fu_carriers: false, fu_customers: true };
const MAX_BCC = 50;

const AUDIENCES: [Audience, string, LucideIcon][] = [["carriers", "Carriers", Truck], ["customers", "Customers", Building2], ["follow_up", "Follow-up", Repeat]];

export default function SendPage() {
  const { st, jobs, toast, guard, signals, sendRequest, openTemplate, showTab, scrollToId } = useApp();
  const [audience, setAudience] = useState<Audience>("carriers");
  const [port, setPort] = useState("");
  const [portInfo, setPortInfo] = useState<{ forPort: string; port: string; unique: number; services: Count[] } | null>(null);  // services at the chosen port
  const [svcOn, setSvcOn] = useState<Set<string>>(() => new Set());
  const [groupsOn, setGroupsOn] = useState<Set<string>>(() => new Set());
  const [campaigns, setCampaigns] = useState<Campaign[] | null>(null);     // earlier sends, for follow-ups
  const [fuCampaign, setFuCampaign] = useState("");
  const [fuDays, setFuDays] = useState("3");
  const [fuSkip, setFuSkip] = useState(true);
  const [template, setTemplate] = useState("");
  const [tplInfo, setTplInfo] = useState<TemplateInfo | null>(null);  // the chosen template's boxes and files
  const [values, setValues] = useState<Record<string, string>>({});  // what was typed in the shipment detail boxes
  const [sig, setSig] = useState({ touched: false, on: true });
  const [attachments, setAttachments] = useState<Attachment[]>([]);
  const [campaign, setCampaign] = useState("");
  const [limit, setLimit] = useState("");
  const [resend, setResend] = useState(false);
  const [impChoice, setImpChoice] = useState(() => remembered<Record<string, boolean>>(IMP_KEY, {}));  // { carriers: true/false, ... } once you change it
  const [bccOn, setBccOn] = useState(false);            // carriers: groups in BCC instead of one email each
  const [bccSize, setBccSize] = useState("20");
  const [preview, setPreview] = useState<{ data: PreviewData; req: SendRequest; n: number } | null>(null);  // { data, req } once Preview was pressed
  const [hiddenJobs, setHiddenJobs] = useState<Partial<Record<Lane, string>>>({});
  const attachInput = useRef<HTMLInputElement>(null);
  const campaignsRef = useRef<Campaign[]>([]);                      // the same list, for the moment right after it was loaded
  // Chomu's commands ("send the rate request to carriers in Houston"): he fills in this form, and the page then does the
  // rest with its own Preview and Send, so the same checks and the same confirmation box apply as when you click
  const [chomuJob, setChomuJob] = useState<{ a: SetupAction; done: (say: string) => void; tell: (t: string) => void; until: number } | null>(null);
  const chomuNow = useRef<ChomuHandler | null>(null);
  const chomuMine = useRef<ChomuHandler | null>(null);
  useEffect(() => {
    const fn: ChomuHandler = (a, tell) => chomuNow.current ? chomuNow.current(a, tell) : Promise.resolve();
    chomuMine.current = fn;
    return onChomu(["setup", "preview", "send", "test", "fill", "fill_cancel"], fn);
  }, []);

  const templates = st ? st.templates : [];
  const ports = st ? st.ports : [];
  const groups = (st && st.customer_groups) || [];
  const sigOn = st && st.has_signature ? (sig.touched ? sig.on : true) : false;
  const services = portInfo && portInfo.forPort === port ? portInfo.services : [];
  const fields = tplInfo ? [...tplInfo.fields].sort((a, b) => Number(a.optional) - Number(b.optional)) : [];
  const fuInfo = (campaigns || []).find((c) => c.campaign === fuCampaign);
  const fuToCustomers = fuInfo ? (fuInfo.to_customers ?? /^customer/i.test(fuInfo.campaign)) : false;
  const impKey = audience === "follow_up" ? (fuToCustomers ? "fu_customers" : "fu_carriers") : audience;
  const high = impChoice[impKey] ?? IMP_START[impKey];
  const importance: Importance = high ? "high" : "normal";
  const setHigh = (on: boolean) => setImpChoice((prev) => {
    const next = { ...prev, [impKey]: on };
    remember(IMP_KEY, next);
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
    api<TemplateInfo>(`/api/template?name=${encodeURIComponent(template)}`)
      .then((t) => { if (live) setTplInfo(t); })
      .catch((e) => toast(errorText(e), true));
    return () => { live = false; };
  }, [template, signals.templates, toast]);

  // a port that is no longer on the list cannot stay chosen
  useEffect(() => {
    if (port && st && !ports.some((p) => p.name === port)) setPort("");
  }, [ports]); // eslint-disable-line react-hooks/exhaustive-deps

  // the services at the chosen port, all ticked to start with
  useEffect(() => {
    if (!port) { setPortInfo(null); return undefined; }
    let live = true;
    api<{ port: string; unique: number; services: Count[] }>(`/api/services?port=${encodeURIComponent(port)}`)
      .then((d) => {
        if (!live) return;
        setPortInfo({ ...d, forPort: port });
        setSvcOn(new Set(d.services.map((s) => s.name)));
      })
      .catch((e) => toast(errorText(e), true));
    return () => { live = false; };
  }, [port, signals.list, toast]);

  const loadCampaigns = useCallback(async (force = false, want: string | null = null) => {
    let list = campaigns;
    if (!list || force) {
      list = (await api<{ campaigns: Campaign[] }>("/api/campaigns")).campaigns;
      setCampaigns(list);
      campaignsRef.current = list;
    }
    let c = want ?? fuCampaign;
    if (!list.some((x) => x.campaign === c)) c = list.length ? list[0].campaign : "";
    setFuCampaign(c);
    return c;
  }, [campaigns, fuCampaign]);

  const pickFollowTemplate = (c: string) => {
    const info = campaignsRef.current.find((x) => x.campaign === c);
    const want = (info?.to_customers ?? /^customer/i.test(c)) ? "customer_follow_up" : "follow_up";
    if (templates.includes(want)) setTemplate(want);
  };

  const chooseAudience = guard(async (aud: Audience) => {
    setAudience(aud);
    const pick = (n: string) => { if (templates.includes(n)) setTemplate(n); };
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
    loadCampaigns(true, sendRequest.campaign).then(pickFollowTemplate).catch((e) => toast(errorText(e), true));
  }, [sendRequest]); // eslint-disable-line react-hooks/exhaustive-deps

  // any change to the form makes the last preview out of date
  const formKey = JSON.stringify([audience, port, [...svcOn], [...groupsOn], fuCampaign, fuDays, fuSkip, template, values,
    sigOn, attachments.map((a) => a.id), campaign, limit, resend, importance, bccOn, bccSize, signals.preview, signals.list, signals.customers, signals.templates]);
  useEffect(() => { setPreview(null); }, [formKey]);

  /** typed: the shipment details to use (those in the boxes, or ones Chomu has just put there) */
  function currentRequest(typed: Record<string, string> = values): SendRequest {
    let who: Pick<SendRequest, "port" | "services" | "groups" | "follow_up">;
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
    const vals: Record<string, string> = {};
    for (const f of fields) vals[f.name] = (typed[f.name] || "").trim();
    const lim = limit.trim();
    return { audience, ...who, template, values: vals, signature: sigOn, campaign: campaign.trim(), resend,
      limit: lim === "" ? null : Number(lim), attachments: attachments.map((a) => a.id), importance, bcc };
  }

  const previewOf = async (req: SendRequest) => {
    const data = await post<PreviewData>("/api/preview", req);
    setPreview({ data, req, n: Date.now() });
    window.scrollTo(0, 0);
    return data;
  };
  const doPreview = () => previewOf(currentRequest());

  // "send it" / "send me a test" with no preview open: make the preview, then hand over to its own buttons
  const previewThen = async (a: ChomuAction, tell: (t: string) => void, typed = values) => {
    const data = await previewOf(currentRequest(typed));
    if (a.do === "preview") return previewWords(data);
    if (!(await until(() => chomuHandler(a.do) !== chomuMine.current))) return previewWords(data);
    return runChomu(a, tell);
  };

  // Chomu asks for the shipment details still empty, one at a time (your answer goes in that box); null: all there
  const askNext = (typed: Record<string, string>, next: Pending["next"], first: boolean) => {
    const missing = fields.filter((f) => !f.optional && !(typed[f.name] || "").trim());
    if (!missing.length) { setPending(null); return null; }
    setPending({ fields: fields.map((f) => ({ name: f.name, label: f.label })), missing: missing.map((f) => f.name),
      field: missing[0].name, next });
    scrollToId("fieldsBox");
    setTimeout(() => document.querySelector<HTMLInputElement>(`[data-field="${missing[0].name}"]`)?.focus(), 400);
    return fieldQuestion(missing[0].name, missing[0].label, first);
  };

  // details Chomu heard ("delivery Atlanta, GA", or the answer to his question): into their boxes, then the next question
  const fill = async (a: Extract<ChomuAction, { do: "fill" }>, tell: (t: string) => void) => {
    const lang = getLang();
    const names = new Set(fields.map((f) => f.name));
    const add: Record<string, string> = {};
    if (a.last) {
      const last = lastValues();
      for (const [k, v] of Object.entries(last)) if (v && (!fields.length || names.has(k))) add[k] = v;
      if (!Object.keys(add).length) return FILLED.noLast[lang];
    }
    for (const [k, v] of Object.entries(a.values || {})) if (v && (!fields.length || names.has(k))) add[k] = v;
    const typed = { ...values, ...add };
    setValues(typed);
    setPreview(null);  // a preview made before would be out of date
    if (!fields.length) return FILLED.noForm[lang];
    const next: Pending["next"] = a.send ? "send" : getPending()?.next || "";
    const question = askNext(typed, next, false);
    if (question) return question;
    if (!next) return FILLED.ready[lang];
    tell(FILLED.done[lang]);
    return previewThen({ do: next }, tell, typed);
  };

  chomuNow.current = async (a, tell) => {
    try {
      if (a.do === "fill_cancel") { setPending(null); return; }
      if (a.do === "fill") return await fill(a, tell);
      if (a.do === "preview") return previewWords(preview ? preview.data : await doPreview());
      if (a.do === "send" || a.do === "test") return askNext(values, a.do, true) || await previewThen(a, tell);
    } catch (e) { setPending(null); return `${errorText(e)} Tell me who should get it, like "send the rate request to carriers in Houston".`; }
    if (a.do !== "setup") return;
    return new Promise<string>((done) => {
      setPreview(null);
      setPending(null);
      (async () => {
        await chooseAudience(a.audience);
        if (a.template) setTemplate(a.template);
        if (a.audience === "carriers" && a.port) setPort(a.port);
        if (a.audience === "customers") setGroupsOn(new Set(a.groups || []));
        if (a.last) { const last = lastValues(); setValues((v) => ({ ...v, ...last })); }
        if (a.values) { const said = a.values; setValues((v) => ({ ...v, ...said })); }
        setChomuJob({ a, done, tell, until: Date.now() + 10000 });
      })();
    });
  };

  // the form is filled in once the port's services and the template's boxes have loaded: then preview, and maybe send
  useEffect(() => {
    if (!chomuJob) return undefined;
    const { a, done, tell } = chomuJob;
    const ready = audience === a.audience && (!a.template || template === a.template) && !!tplInfo && tplInfo.name === template
      && (a.audience !== "carriers" || !a.port || (port === a.port && !!portInfo && portInfo.forPort === port))
      && (a.audience !== "follow_up" || campaigns !== null);
    if (!ready) {
      const t = setTimeout(() => {
        setChomuJob(null);
        done("I couldn't finish setting that up. Have a look at the Send emails page.");
      }, Math.max(0, chomuJob.until - Date.now()));
      return () => clearTimeout(t);
    }
    setChomuJob(null);
    if (a.audience === "carriers" && !a.port) { scrollToId("sendForm"); done(""); return undefined; }  // he asked which port
    const question = askNext(values, a.send ? "send" : "preview", true);
    if (question) { done(question); return undefined; }
    (async () => {
      try {
        const data = await previewOf(currentRequest());
        if (!a.send) { done(previewWords(data)); return; }
        if (!(await until(() => chomuHandler("send") !== chomuMine.current))) { done(previewWords(data)); return; }
        done((await runChomu({ do: "send" }, tell)) || "");
      } catch (e) { done(errorText(e)); }
    })();
    return undefined;
  }, [chomuJob, audience, template, tplInfo, port, portInfo, campaigns, values]); // eslint-disable-line react-hooks/exhaustive-deps

  const addAttachments = guard(async (files: File[]) => {
    let list = attachments;
    for (const file of files) {
      const used = list.reduce((n, a) => n + a.size, 0);
      if (!file.size) { toast(`${file.name} is empty.`, true); continue; }
      if (used + file.size > 3 * 1024 * 1024) { toast(`${file.name} is too big: attachments must add up to 3 MB or less.`, true); continue; }
      const a = await uploadFile<Attachment>("/api/attachment", file);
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

  const toggle = (set: Set<string>, setter: (s: Set<string>) => void, name: string, on: boolean) => setter((() => { const s = new Set(set); if (on) s.add(name); else s.delete(name); return s; })());

  const selectAll = (names: string[], setter: (s: Set<string>) => void) => (
    <span className="flex gap-1">
      <Button type="button" variant="ghost" size="xs" onClick={() => setter(new Set(names))}>Select all</Button>
      <Button type="button" variant="ghost" size="xs" onClick={() => setter(new Set())}>Clear</Button>
    </span>
  );
  const linked = new Set((st?.customer_link?.groups || []).map((g) => g.toLowerCase()));
  const portInfoNow = portInfo && portInfo.forPort === port ? portInfo : null;

  return (
    <>
      {preview && st && (
        <PreviewCard key={preview.n} preview={preview} skipReplied={fuSkip} onChange={previewOf} onBack={() => { setPreview(null); window.scrollTo(0, 0); }}
          onSent={(lane) => {
            setPreview(null);
            setHiddenJobs((h) => ({ ...h, [lane]: undefined }));
            scrollToId("jobCard-" + lane);
          }} />
      )}
      <div className={preview ? "hidden" : ""}>
        <PageHeader title="Send emails" sub="Choose who gets it and what it says. Nothing goes out until you have checked it and confirmed." />
        {LANE_NAMES.map((lane) => {
          const job = jobs[lane];
          if (!job || (!job.running && hiddenJobs[lane] === job.id)) return null;
          return <JobCard key={lane} lane={lane} job={job} onHide={() => setHiddenJobs((h) => ({ ...h, [lane]: job.id }))} />;
        })}

        <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_300px]">
          <div className="min-w-0 space-y-6">
            {/* ---------------- who */}
            <Panel id="sendForm" title="Who should get it?">
              <Tabs value={audience} onValueChange={(v) => chooseAudience(v as Audience)}>
                <TabsList id="audience" className="mb-5 h-10! w-full max-w-md">
                  {AUDIENCES.map(([value, title, Icon]) => <TabsTrigger key={value} value={value} className="h-8"><Icon />{title}</TabsTrigger>)}
                </TabsList>
              </Tabs>

              {audience === "carriers" && (
                <div id="audCarriers" className="space-y-5">
                  <Field title="Port" hint={portInfoNow ? `${fmt(portInfoNow.unique)} ${plural(portInfoNow.unique, "carrier", "carriers")} at this port. Each address is counted once.` : undefined}>
                    {(id) => (st && !ports.length ? (
                      <div className="flex flex-wrap items-center gap-3 text-muted-foreground">{st.list_error || "No ports found."}
                        <Button type="button" variant="outline" size="sm" onClick={() => showTab("list")}>Add your carriers</Button></div>
                    ) : (
                      <Combobox id={id} value={port} onChange={setPort} placeholder="Choose a port" searchHint="Type to find a port, e.g. Savannah"
                        nothing="No port matches. Add carriers for it on the Carrier list page."
                        options={ports.map((p) => ({ value: p.name, title: p.name, side: fmt(p.count) }))} />
                    ))}
                  </Field>
                  {services.length > 0 && (
                    <div>
                      <div className="mb-1.5 flex items-center justify-between"><span className="text-[13px] font-medium">Services at this port</span>
                        {services.length > 1 && selectAll(services.map((s) => s.name), setSvcOn)}</div>
                      <div className="flex flex-wrap gap-2" id="services">
                        {services.map((s) => <TickChip key={s.name} title={s.name} count={s.count} checked={svcOn.has(s.name)} onChange={(on) => toggle(svcOn, setSvcOn, s.name, on)} />)}
                      </div>
                      <Hint className="mt-2">A carrier listed under several ticked services still gets just one email.</Hint>
                    </div>
                  )}
                </div>
              )}

              {audience === "customers" && (groups.length ? (
                <div>
                  <div className="mb-1.5 flex items-center justify-between"><span className="text-[13px] font-medium">Customer groups</span>
                    {groups.length > 1 && selectAll(groups.map((g) => g.name), setGroupsOn)}</div>
                  <div className="grid gap-x-6 sm:grid-cols-2" id="groupChips">
                    {groups.map((g) => (
                      <label key={g.name} className="flex items-center gap-3 border-b py-2.5 font-medium hover:bg-muted/50">
                        <Checkbox checked={groupsOn.has(g.name)} onCheckedChange={(v) => toggle(groupsOn, setGroupsOn, g.name, v === true)} />
                        <span className="min-w-0 flex-1 truncate">{g.name}</span>
                        {linked.has(g.name.toLowerCase()) && <FileSpreadsheet className="size-4 shrink-0 text-success" aria-label="Follows your Excel file" />}
                        <span className="font-normal text-muted-foreground tabular-nums">{fmt(g.count)}</span>
                      </label>
                    ))}
                  </div>
                  <Hint className="mt-3">A customer in several ticked groups still gets just one email.</Hint>
                </div>
              ) : (
                <div className="flex flex-wrap items-center gap-3 text-muted-foreground">{st?.customers_error || "No customers yet."}
                  <Button type="button" variant="outline" size="sm" onClick={() => showTab("customers")}>Add your customers</Button></div>
              ))}

              {audience === "follow_up" && (
                <div className="space-y-4">
                  <Field title="Follow up on this earlier send">
                    {(id) => (campaigns && campaigns.length ? (
                      <Combobox id={id} value={fuCampaign} placeholder="Choose a send" searchHint="Type to find a send" nothing="No send matches."
                        onChange={(c) => { setFuCampaign(c); pickFollowTemplate(c); }}
                        options={campaigns.map((c) => ({ value: c.campaign, title: c.campaign, detail: campaignDays(c), side: `${fmt(c.sent)} emailed` }))} />
                    ) : <p className="text-muted-foreground">{campaigns ? "Nothing has been sent yet." : "Loading…"}</p>)}
                  </Field>
                  <TextField title="Wait at least" className="w-64" type="number" min="0" max="365" value={fuDays} onChange={(e) => setFuDays(e.target.value)}
                    hint="Days since they were last emailed." />
                  <SwitchRow title="Skip anyone who replied" checked={fuSkip} onChange={setFuSkip} hint={followHint(st, fuSkip)} />
                </div>
              )}
            </Panel>

            {/* ---------------- message */}
            <Panel title="What should it say?">
              <div className="flex items-end gap-2">
                <Field title="Email template" className="flex-1" hint={tplInfo && tplInfo.name === template ? <>Subject: {tplInfo.subject}</> : undefined}>
                  {(id) => (
                    <Select value={template} onValueChange={(v) => v && setTemplate(v)}>
                      <SelectTrigger id={id} className="w-full" data-template={template}><SelectValue placeholder="Choose a template" /></SelectTrigger>
                      <SelectContent position="popper">{templates.map((t) => <SelectItem key={t} value={t} title={t}>{label(t)}</SelectItem>)}</SelectContent>
                    </Select>
                  )}
                </Field>
                <Button type="button" variant="outline" className={tplInfo && tplInfo.name === template ? "mb-[27px]" : ""} disabled={!template}
                  onClick={() => openTemplate(template)}><PenLine />Edit</Button>
              </div>

              {fields.length > 0 && (
                <div className="mt-5 border-t pt-4" id="fieldsBox">
                  <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                    <h3 className="font-semibold">Shipment details</h3>
                    <Button type="button" variant="ghost" size="sm" className="-mr-2.5 text-muted-foreground" onClick={fillLast}><History />Use the last shipment</Button>
                  </div>
                  <div className="grid gap-x-4 gap-y-4 sm:grid-cols-2" id="fieldsGrid">
                    {fields.map((f) => {
                      const help = FIELD_HELP[f.name] || {};
                      const listId = help.list ? "fl_" + f.name : undefined;
                      return (
                        <div key={f.name} className={help.wide ? "sm:col-span-2" : ""}>
                          <TextField title={f.label} optional={f.optional} data-field={f.name} list={listId}
                            placeholder={help.ph || (f.optional ? "Leave empty to skip" : "")}
                            value={values[f.name] || ""} onChange={(e) => setValues((v) => ({ ...v, [f.name]: e.target.value }))} />
                          {listId && <datalist id={listId}>{help.list!.map((v) => <option key={v} value={v} />)}</datalist>}
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              <div className="mt-5 divide-y border-t">
                <SwitchRow id="sigCheck" title="Add my signature" checked={sigOn} disabled={!st || !st.has_signature} onChange={(on) => setSig({ touched: true, on })}
                  hint={st && !st.has_signature ? "No signature yet. Set one up under Templates & signature." : undefined} />
                <SwitchRow id="impCheck" title={<span className="inline-flex items-center gap-1.5">High importance{high && <CircleAlert className="size-4 text-destructive" />}</span>}
                  checked={high} onChange={setHigh} hint={`Shows a red ! in Outlook. Remembered for ${impWho}.`} />
                <div className="pt-3">
                  <div className="flex items-center justify-between gap-4">
                    <div><div className="font-medium">Attachments</div>
                      <Hint>{tplInfo && tplInfo.files.length > 0 ? `Always sent with this template: ${tplInfo.files.map((f) => f.name).join(", ")}.` : "Files and pictures together: up to 3 MB per email."}</Hint></div>
                    <Button type="button" variant="outline" size="sm" onClick={() => attachInput.current?.click()}><Plus />Attach a file</Button>
                  </div>
                  <div className="mt-2.5 flex flex-wrap gap-2 empty:hidden">
                    {attachments.map((a) => (
                      <FileChip key={a.id} name={a.name} size={a.size} onRemove={async () => {
                        await post("/api/attachment/remove", { id: a.id });
                        setAttachments((list) => list.filter((x) => x.id !== a.id));
                      }} />
                    ))}
                  </div>
                  <input type="file" multiple className="hidden" ref={attachInput}
                    onChange={(e) => { const files = [...(e.target.files || [])]; e.target.value = ""; addAttachments(files); }} />
                </div>
              </div>
            </Panel>

            {/* ---------------- options */}
            <Panel title="How should it go out?">
              {audience === "carriers" && (
                <div id="bccChoice">
                  <RadioGroup value={bccOn ? "bcc" : "one"} onValueChange={(v) => setBccOn(v === "bcc")} className="gap-0 divide-y rounded-lg border">
                    <ModeRow value="one" title="One email per carrier" on={!bccOn}>Each carrier gets their own email, greeted by name. Best for replies.</ModeRow>
                    <ModeRow value="bcc" title="Groups in BCC" on={bccOn}
                      side={<label className="flex items-center gap-2 text-[13px] text-muted-foreground">up to
                        <Input type="number" min="2" max={MAX_BCC} value={bccSize} aria-label="Carriers per BCC email" className="h-8 w-16"
                          onChange={(e) => { setBccSize(e.target.value); setBccOn(true); }} />per email</label>}>
                      One email goes to you with the carriers hidden in BCC. Fewer emails go out, but it cannot greet anyone by name and is
                      a little more likely to land in spam.
                    </ModeRow>
                  </RadioGroup>
                  {bccOn && (
                    <Hint className="mt-3"><b className="font-semibold text-foreground">Your Inbox copy will not show the carriers.</b> Email hides BCC names
                      from everyone who receives it, including you. To see who got it, open the same email in <b className="font-semibold text-foreground">Sent Items</b>.</Hint>
                  )}
                </div>
              )}
              <More title="More options" className={audience === "carriers" ? "mt-4" : ""}>
                <div className="grid gap-4 sm:grid-cols-2">
                  <TextField title="Campaign name" optional placeholder="Empty = template + port + shipment details" value={campaign} onChange={(e) => setCampaign(e.target.value)}
                    hint="Anyone already emailed in the same campaign is skipped, so sending the same shipment again just continues where it stopped." />
                  <TextField title="Most emails this time" optional type="number" min="1" placeholder="Empty = up to today's limit" value={limit} onChange={(e) => setLimit(e.target.value)} />
                </div>
                <div className="mt-3 border-t">
                  <SwitchRow title={`Send again to ${nounFor(audience, 2)} already emailed`} checked={resend} onChange={setResend}
                    hint="Only when you mean to email them a second time. The do-not-email list and today's limit still apply." />
                </div>
              </More>
            </Panel>
          </div>

          <aside className="rounded-xl border bg-card p-5 shadow-[0_1px_2px_rgb(15_23_42/0.04)] lg:sticky lg:top-7" aria-label="Your send">
            <h2 className="mb-1 text-[15px] font-semibold tracking-[-0.01em]">Your send</h2>
            <Summary st={st} audience={audience} port={port} services={services} svcOn={svcOn} groups={groups} groupsOn={groupsOn}
              fuCampaign={fuCampaign} fuDays={fuDays} fuSkip={fuSkip} template={template} fields={fields} values={values}
              sigOn={sigOn} files={attachments.length + (tplInfo ? tplInfo.files.length : 0)} campaign={campaign} limit={limit} resend={resend}
              importance={importance} bcc={audience === "carriers" && bccOn ? bccSize : ""} />
            <BusyButton id="previewBtn" size="lg" className="mt-4 h-11 w-full text-[15px]" busyText="Checking…" onClick={doPreview}>Preview<ArrowRight /></BusyButton>
            <Hint className="mt-2 text-center">Shows the numbers and a sample email. Nothing is sent yet.</Hint>
          </aside>
        </div>
      </div>
    </>
  );
}

function ModeRow({ value, title, on, side, children }: { value: string; title: string; on: boolean; side?: ReactNode; children: ReactNode }) {
  return (
    <div className={cn("flex flex-wrap items-center gap-x-6 gap-y-2 px-4 py-3 transition-colors first:rounded-t-lg last:rounded-b-lg", on && "bg-info-soft")}>
      <label className="flex min-w-60 flex-1 items-start gap-3">
        <RadioGroupItem value={value} className="mt-0.5 bg-card" />
        <span><span className="block font-medium">{title}</span><span className="block text-[13px] leading-relaxed text-muted-foreground">{children}</span></span>
      </label>
      {side}
    </div>
  );
}

type SetupAction = Extract<ChomuAction, { do: "setup" }>;

/** what Chomu says about a preview */
function previewWords(p: PreviewData) {
  const who = nounFor(p.audience, p.to_send);
  const head = p.to_send ? `${fmt(p.to_send)} ${who} would get it.` : "Nobody would get it right now.";
  const problems = p.problems.length ? ` Before sending: ${p.problems.join(" ")}` : "";
  return `${head}${problems} Nothing is sent yet.${p.to_send && !p.problems.length ? " Say \"Chomu, send it\" or press Send when you're ready." : ""}`;
}

function campaignDays(c: Campaign) {
  const first = when(c.first, false), last = when(c.last, false);
  return first === last ? first : `${first} to ${last}`;
}

function followHint(st: AppState | null, skip: boolean) {
  if (!st) return "";
  if (!skip) return "Everyone from that send gets the follow-up, even people who already replied.";
  if (st.provider !== "microsoft") return "Spotting replies works with Microsoft 365 only. With Google, people who replied " +
    "will get the follow-up too, so check the address list on the next step.";
  if (!st.can_read_mail) return "Carrier Mailer cannot see replies yet: on the Bounced & do-not-email page, click " +
    "\"Allow reading bounce notices\" (one time). Until then, people who replied will get the follow-up too.";
  return `Replies are checked every 20 minutes while Carrier Mailer is open${st.replies_checked ? ` (last: ${st.replies_checked})` : ""}. ` +
    "Click Check now on the Bounced & do-not-email page for the latest.";
}

// "Your send": what the form adds up to, beside it
function Summary({ st, audience, port, services, svcOn, groups, groupsOn, fuCampaign, fuDays, fuSkip, template, fields,
  values, sigOn, files, campaign, limit, resend, importance, bcc }: {
  st: AppState | null; audience: Audience; port: string; services: Count[]; svcOn: Set<string>; groups: Count[]; groupsOn: Set<string>;
  fuCampaign: string; fuDays: string; fuSkip: boolean; template: string; fields: TemplateInfo["fields"]; values: Record<string, string>;
  sigOn: boolean; files: number; campaign: string; limit: string; resend: boolean; importance: Importance; bcc: string;
}) {
  const rows: [state: "ok" | "todo" | "warn", name: string, text: string][] = [];
  const row = (state: "ok" | "todo" | "warn", name: string, text: string) => rows.push([state, name, text]);
  if (audience === "carriers") {
    const info = port && st ? st.ports.find((p) => p.name === port) : null;
    row(port ? "ok" : "todo", "To", port ? `Carriers at ${port}${info ? `, up to ${fmt(info.count)}` : ""}` : "Choose a port");
    if (port && services.length) {
      const on = services.map((s) => s.name).filter((n) => svcOn.has(n));
      row(on.length ? "ok" : "warn", "Services", !on.length ? "Tick at least one service"
        : on.length === services.length ? (services.length === 1 ? services[0].name : `All ${services.length}`) : on.join(", "));
    }
  } else if (audience === "customers") {
    const chosen = groups.filter((g) => groupsOn.has(g.name));
    const n = chosen.reduce((a, g) => a + g.count, 0);
    row(chosen.length ? "ok" : "todo", "To", chosen.length ? `Customers in ${chosen.map((g) => g.name).join(", ")}, up to ${fmt(n)}` : "Tick a customer group");
  } else {
    row(fuCampaign ? "ok" : "todo", "To", fuCampaign ? `Follow-up of "${fuCampaign}"` : "Choose an earlier send");
    if (fuCampaign) row("ok", "Wait", `At least ${fmt(Number(fuDays || 0))} days` + (fuSkip ? ", skipping anyone who replied" : ""));
  }
  row(template ? "ok" : "todo", "Template", template ? label(template) : "Choose a template");
  if (fields.length) {
    const empty = fields.filter((f) => !f.optional && !(values[f.name] || "").trim()).length;
    const filled = fields.filter((f) => (values[f.name] || "").trim()).length;
    row(empty ? "warn" : "ok", "Shipment", empty ? `${empty} ${plural(empty, "detail", "details")} still to fill in` : `${filled} of ${fields.length} details filled in`);
  }
  const noSig = !!st && !st.has_signature;
  row(sigOn || !noSig ? "ok" : "todo", "Signature", sigOn ? "Added" : noSig ? "Not set up yet" : "Left off");
  if (files) row("ok", "Files", `${files} ${plural(files, "attachment", "attachments")}`);
  if (audience === "carriers") row("ok", "How", bcc ? `BCC groups of ${bcc}` : "One email per carrier");
  row("ok", "Importance", importance === "high" ? "High" : "Normal");
  const extra: string[] = [];
  if (campaign.trim()) extra.push(`campaign "${campaign.trim()}"`);
  if (limit.trim()) extra.push(`at most ${limit.trim()} emails`);
  if (resend) extra.push(`sending again to ${nounFor(audience, 2)} already emailed`);
  if (extra.length) row(resend ? "warn" : "ok", "Options", extra.join("; "));
  return (
    <dl id="sumList" className="divide-y text-[13px]">
      {rows.map(([state, name, text]) => (
        <div key={name} data-state={state} className="flex gap-3 py-2">
          <dt className="w-[74px] shrink-0 text-muted-foreground">{name}</dt>
          <dd className={cn("min-w-0 flex-1 font-medium break-words", state === "todo" && "font-normal text-muted-foreground", state === "warn" && "text-warning")}>{text}</dd>
        </div>
      ))}
    </dl>
  );
}
