import { useEffect, useRef, useState, type MouseEvent, type ReactNode } from "react";
import { cn } from "cn";
import {
  AlignCenter, AlignLeft, Bold, Check, ChevronDown, Highlighter, ImagePlus, Italic, Link, List, ListOrdered, Plus, RemoveFormatting,
  Signature, Strikethrough, Underline, ZoomIn, ZoomOut,
} from "lucide-react";
import { ask } from "../components/confirm";
import { BusyButton, FileChip, Hint, More, Notice, PageHeader, Panel, Prose, TextField } from "../components/shared";
import { Button } from "../components/ui/button";
import { Checkbox } from "../components/ui/checkbox";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "../components/ui/dropdown-menu";
import { Input } from "../components/ui/input";
import { useApp } from "../context";
import { ApiError, BUILTIN, SIG, api, errorText, label, post, uploadFile } from "../lib/api";
import type { FileInfo, TemplateInfo } from "../lib/types";

const NEW_TEMPLATE = "<div>Hi,</div><div><br></div><div>Please help me with your best rates for the shipment below.</div>" +
  "<div><br></div><div><b>PICK UP:</b> Port of {port}</div><div><br></div>";
const FONTS = ["Calibri", "Arial", "Verdana", "Tahoma", "Georgia", "Times New Roman", "Courier New"];
const SIZES = [["2", "Small", "text-xs"], ["3", "Normal", "text-sm"], ["4", "Large", "text-base"], ["5", "Larger", "text-lg"], ["6", "Huge", "text-2xl"]];

const keepSel = (e: MouseEvent) => e.preventDefault();  // pressing a toolbar button must not take the cursor out of the text

// The editor is a plain editable box that the browser formats itself (bold, lists, pictures…).
// React never redraws what is inside it; the code below reads and writes it directly.
export default function TemplatesPage({ active }: { active: boolean }) {
  const { st, refresh, toast, guard, bump, editorRequest } = useApp();
  const editor = useRef<HTMLDivElement>(null);
  const savedRange = useRef<Range | null>(null);
  const pickedImg = useRef<HTMLImageElement | null>(null);
  const dirty = useRef(false);
  const opened = useRef(false);
  const handledRequest = useRef<number | null>(null);
  const imgInput = useRef<HTMLInputElement>(null);
  const fileInput = useRef<HTMLInputElement>(null);
  const nameInput = useRef<HTMLInputElement>(null);
  const [loaded, setLoaded] = useState<string | null>(null);  // SIG, a template name, or null for a new template
  const [wasText, setWasText] = useState(false);
  const [name, setName] = useState("");
  const [subject, setSubject] = useState("");
  const [files, setFiles] = useState<FileInfo[]>([]);
  const [text, setText] = useState("");                       // the editor's words, for the warnings under it
  const [unsaved, setUnsaved] = useState(false);
  const [picked, setPicked] = useState(false);                // a picture in the text is selected
  const [link, setLink] = useState<string | null>(null);      // the "Add a link" box: null, or what is typed in it
  const [newField, setNewField] = useState({ name: "", optional: false });
  const sig = loaded === SIG;
  const names = st ? st.templates : [];

  const setDirty = (on: boolean) => { dirty.current = on; setUnsaved(on); };
  const changed = () => { setDirty(true); setText(editor.current!.innerText); };
  const fill = (html: string) => { editor.current!.innerHTML = html; setText(editor.current!.innerText); };
  const pick = (img: HTMLImageElement | null) => {
    pickedImg.current?.classList.remove("picked");
    if (pickedImg.current?.classList.length === 0) pickedImg.current.removeAttribute("class");
    pickedImg.current = img;
    img?.classList.add("picked");
    setPicked(!!img);
  };
  const confirmDiscard = async () => !dirty.current || ask({ title: "Leave without saving?", yes: "Discard the changes", no: "Keep editing", danger: true,
    text: "The changes you made in the editor have not been saved." });

  async function openEditor(key: string) {
    if (!(await confirmDiscard())) return;
    if (key === SIG) {
      const { body } = await api<{ body: string }>("/api/signature");
      pick(null);
      fill(body);
      setLoaded(SIG); setWasText(false);
    } else {
      const t = await api<TemplateInfo>(`/api/template?name=${encodeURIComponent(key)}`);
      pick(null);
      fill(t.body);
      setLoaded(t.name); setWasText(t.was_text); setName(t.name); setSubject(t.subject); setFiles(t.files || []);
    }
    setDirty(false); savedRange.current = null;
    setLink(null);
  }

  // open a template the first time this page is shown, or the one asked for from the Send page
  useEffect(() => {
    if (!st) return;
    if (editorRequest && editorRequest.n !== handledRequest.current) {
      handledRequest.current = editorRequest.n;
      opened.current = true;
      openEditor(editorRequest.name).catch((e) => toast(errorText(e), true));
    } else if (active && !opened.current) {
      opened.current = true;
      openEditor(names.includes("rate_request") ? "rate_request" : (names[0] || SIG)).catch((e) => toast(errorText(e), true));
    }
  }, [active, editorRequest, st]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    document.execCommand("defaultParagraphSeparator", false, "div");
    // keep the editor's selection while toolbar controls are used
    const keep = () => {
      const s = document.getSelection();
      if (s?.rangeCount && editor.current?.contains(s.anchorNode)) savedRange.current = s.getRangeAt(0).cloneRange();
    };
    const leave = (e: BeforeUnloadEvent) => { if (dirty.current) e.preventDefault(); };
    document.addEventListener("selectionchange", keep);
    window.addEventListener("beforeunload", leave);
    return () => { document.removeEventListener("selectionchange", keep); window.removeEventListener("beforeunload", leave); };
  }, []);

  function exec(cmd: string, value?: string) {
    editor.current!.focus();
    const s = document.getSelection();
    if (savedRange.current && s) {
      s.removeAllRanges();
      s.addRange(savedRange.current);
    }
    // plain <b>/<i>/<u>/<font> tags (what Outlook itself writes); highlight needs CSS
    document.execCommand("styleWithCSS", false, String(cmd === "hiliteColor"));
    document.execCommand(cmd, false, value);
    changed();
  }

  async function insertImageFile(file: File) {
    if (!/^image\/(png|jpe?g|gif)$/.test(file.type)) throw new Error("Use a PNG, JPG or GIF picture.");
    if (file.size > 400 * 1024) throw new Error("That picture is bigger than 400 KB. Please use a smaller logo image.");
    const url = await new Promise<string>((resolve, reject) => {
      const r = new FileReader(); r.onload = () => resolve(r.result as string); r.onerror = reject; r.readAsDataURL(file);
    });
    const img = await new Promise<HTMLImageElement | null>((resolve) => {
      const i = new Image(); i.onload = () => resolve(i); i.onerror = () => resolve(null); i.src = url;
    });
    const width = Math.min(img ? img.naturalWidth : 200, sig ? 220 : 480);
    exec("insertHTML", `<img src="${url}" width="${width}" alt="">`);
  }
  function resizePicked(factor: number) {
    const img = pickedImg.current;
    if (!img || !editor.current!.contains(img)) { toast("Click a picture in the text first.", true); return; }
    img.setAttribute("width", String(Math.max(40, Math.min(700, Math.round((img.width || 200) * factor)))));
    img.removeAttribute("height");
    setDirty(true);
  }
  const addLink = () => {
    let url = (link || "").trim();
    if (!url) return;
    if (!/^(https?:\/\/|mailto:|tel:)/i.test(url)) url = url.includes("@") ? "mailto:" + url : "https://" + url;
    setLink(null);
    exec("createLink", url);
  };
  const insertField = () => {
    const f = newField.name.trim().toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "");
    if (!/^[a-z_][a-z0-9_]*$/.test(f)) { toast("Type a short name for the detail, like delivery or weight.", true); return; }
    if (BUILTIN.includes(f)) { toast(`{${f}} is filled in automatically; use the button above.`, true); return; }
    exec("insertText", newField.optional ? `{${f}|}` : `{${f}}`);
    setNewField({ ...newField, name: "" });
  };

  const newTemplate = guard(async () => {
    if (!(await confirmDiscard())) return;
    opened.current = true;
    pick(null);
    savedRange.current = null;
    setLoaded(null); setWasText(false); setName(""); setSubject(""); setFiles([]); setLink(null);
    fill(NEW_TEMPLATE);
    setDirty(false);
    setTimeout(() => nameInput.current?.focus(), 0);
  });

  const save = async () => {
    pick(null);
    if (sig) {
      const res = await post<{ body: string }>("/api/signature", { body: editor.current!.innerHTML });
      fill(res.body);
      setDirty(false);
      await refresh();
      bump("preview");
      toast(res.body ? "Signature saved. It goes under every email." : "Signature removed.");
      return;
    }
    const body = { name: name.trim(), subject, body: editor.current!.innerHTML, old_name: loaded };
    let res: TemplateInfo;
    try {
      res = await post<TemplateInfo>("/api/template", body);
    } catch (e) {
      // another template already has this name: replace it only if you say so
      if (!(e instanceof ApiError && e.data?.exists)) throw e;
      if (!(await ask({ title: "Replace that template?", yes: "Replace it", no: "Choose another name", danger: true, text: e.message }))) {
        nameInput.current?.focus();
        return;
      }
      res = await post<TemplateInfo>("/api/template", { ...body, replace: true });
    }
    fill(res.body);
    setDirty(false);
    setLoaded(res.name); setWasText(false); setName(res.name); setFiles(res.files || []);
    await refresh();
    bump("templates");
    toast(`Template "${res.name}" saved.`);
  };

  const addFiles = guard(async (list: File[]) => {
    let latest: FileInfo[] | null = null;
    for (const file of list) {
      if (file.size > 3 * 1024 * 1024) throw new Error(`${file.name} is too big: attachments must add up to 3 MB or less.`);
      latest = (await uploadFile<{ files: FileInfo[] }>(`/api/template-file?name=${encodeURIComponent(loaded!)}`, file)).files;
    }
    if (latest) setFiles(latest);
    bump("templates");
  });

  // the warnings under the editor
  const all = text + (sig ? "" : "\n" + subject);
  const placeholders = [...new Set(all.match(/\[(?:your|company)[^\]]*\]/gi) || [])];
  const boxes = sig ? [] : [...new Set([...all.matchAll(/\{([A-Za-z_][A-Za-z0-9_]*)(?:\|[^{}<>\n]*)?\}/g)].map((m) => m[1]).filter((f) => !BUILTIN.includes(f)))];
  const insert = (t: string) => (
    <button key={t} type="button" onMouseDown={keepSel} onClick={() => exec("insertText", t)}
      className="rounded-md border border-input bg-card px-2 py-1 font-mono text-xs transition-colors outline-none hover:border-primary hover:bg-info-soft focus-visible:ring-[3px] focus-visible:ring-ring/50">{t}</button>
  );

  return (
    <>
      <PageHeader title="Templates & signature" sub="The emails you send, and the signature that goes under them.">
        <Button type="button" variant="outline" onClick={newTemplate}><Plus />New template</Button>
      </PageHeader>
      <div className="grid items-start gap-6 lg:grid-cols-[220px_minmax(0,1fr)]">
        <nav id="tplList" aria-label="Templates" className="space-y-0.5 lg:sticky lg:top-7">
          <Item on={sig} onClick={guard(() => openEditor(SIG))}><Signature className="size-4" />My signature</Item>
          <div className="px-2.5 pt-3 pb-1 text-xs font-medium text-muted-foreground">Templates</div>
          {names.map((n) => <Item key={n} on={n === loaded} title={n} onClick={guard(() => openEditor(n))}>{label(n)}</Item>)}
          {loaded === null && opened.current && <Item on onClick={() => nameInput.current?.focus()}>New template</Item>}
        </nav>

        <div className="min-w-0 space-y-6">
          <Panel title={sig ? "My signature" : loaded ? label(loaded) : "New template"}
            sub={sig ? "Goes under every email. You can switch it off for a single send." : undefined}
            actions={(
              <>
                {unsaved && <span className="text-[13px] text-muted-foreground">Not saved yet</span>}
                <BusyButton busyText="Saving…" onClick={save}><Check />{sig ? "Save signature" : "Save template"}</BusyButton>
              </>
            )}>
            {!sig && wasText && <Notice kind="info" className="mb-4">This template was plain text. It is shown here as a formatted email; saving keeps it formatted.</Notice>}
            {sig && <Hint className="mb-4">Put your sign-off, name, title, phone and MC number here. To add a logo, use the picture button or paste an image.</Hint>}
            {!sig && (
              <div className="mb-5 grid gap-4 sm:grid-cols-[240px_minmax(0,1fr)]">
                <TextField title="Template name" maxLength={60} placeholder="e.g. rate_request" ref={nameInput} value={name}
                  onChange={(e) => { setName(e.target.value); setDirty(true); }} hint="A new name saves a copy." />
                <TextField title="Subject" placeholder="e.g. Rate request - Port of {port} - {equipment}" value={subject}
                  onChange={(e) => { setSubject(e.target.value); setDirty(true); }} />
              </div>
            )}

            <div className="overflow-clip rounded-lg border border-input shadow-xs focus-within:border-ring focus-within:ring-[3px] focus-within:ring-ring/50">
              <div className="sticky top-0 z-10 bg-muted">
              <div id="toolbar" role="toolbar" aria-label="Formatting" className="flex flex-wrap items-center gap-0.5 border-b px-1.5 py-1">
                <Pick text="Font" items={FONTS.map((f) => [f, f, ""])} look={(f) => ({ fontFamily: f })} onPick={(f) => exec("fontName", f)} />
                <Pick text="Size" items={SIZES} onPick={(s) => exec("fontSize", s)} />
                <Sep />
                <Tool title="Bold (Ctrl+B)" onClick={() => exec("bold")}><Bold /></Tool>
                <Tool title="Italic (Ctrl+I)" onClick={() => exec("italic")}><Italic /></Tool>
                <Tool title="Underline (Ctrl+U)" onClick={() => exec("underline")}><Underline /></Tool>
                <Tool title="Strikethrough" onClick={() => exec("strikeThrough")}><Strikethrough /></Tool>
                <ColorTool title="Text colour" initial="#c00000" onPick={(v) => exec("foreColor", v)}><span className="text-[13px] leading-none font-semibold">A</span></ColorTool>
                <ColorTool title="Highlight" initial="#ffff00" onPick={(v) => exec("hiliteColor", v)}><Highlighter className="size-3.5" /></ColorTool>
                <Sep />
                <Tool title="Bullet list" onClick={() => exec("insertUnorderedList")}><List /></Tool>
                <Tool title="Numbered list" onClick={() => exec("insertOrderedList")}><ListOrdered /></Tool>
                <Tool title="Align left" onClick={() => exec("justifyLeft")}><AlignLeft /></Tool>
                <Tool title="Center" onClick={() => exec("justifyCenter")}><AlignCenter /></Tool>
                <Sep />
                <Tool title="Add a link" onClick={() => setLink("")}><Link /></Tool>
                <Tool title="Insert a picture, for example your logo" onClick={() => imgInput.current?.click()}><ImagePlus /></Tool>
                {picked && (
                  <>
                    <Tool title="Make the picture smaller" onClick={() => resizePicked(0.8)}><ZoomOut /></Tool>
                    <Tool title="Make the picture bigger" onClick={() => resizePicked(1.25)}><ZoomIn /></Tool>
                  </>
                )}
                <Sep />
                <Tool title="Remove formatting from the selected text" onClick={() => exec("removeFormat")}><RemoveFormatting /></Tool>
              </div>
              {link !== null && (
                <div className="flex items-center gap-2 border-b px-2 py-2">
                  <Input autoFocus autoComplete="off" className="h-8" aria-label="Link" placeholder="https://www.yourcompany.com  or  you@yourcompany.com" value={link}
                    onChange={(e) => setLink(e.target.value)}
                    // the Enter key must not go on into the email text (it would replace the selected words)
                    onKeyDown={(e) => {
                      if (e.key === "Enter") { e.preventDefault(); addLink(); }
                      if (e.key === "Escape") setLink(null);
                    }} />
                  <Button type="button" size="sm" onClick={addLink}>Add link</Button>
                  <Button type="button" size="sm" variant="ghost" onClick={() => setLink(null)}>Cancel</Button>
                </div>
              )}
              </div>
              <div id="editor" className="raw paper editor" role="textbox" aria-multiline="true" aria-label={sig ? "Signature" : "Email text"}
                contentEditable suppressContentEditableWarning spellCheck ref={editor} onInput={changed}
                onPaste={(e) => {
                  const file = [...(e.clipboardData?.files || [])].find((f) => f.type.startsWith("image/"));
                  if (file) { e.preventDefault(); guard(insertImageFile)(file); }
                }}
                onMouseDown={(e) => pick(e.target instanceof HTMLImageElement ? e.target : null)} />
            </div>
            <input type="file" accept="image/png,image/jpeg,image/gif" className="hidden" ref={imgInput}
              onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) guard(insertImageFile)(f); }} />

            <div id="tplWarn" className="mt-4 space-y-3 empty:hidden">
              {placeholders.length > 0 && <Notice kind="warn">{`Replace these with your real details before sending: ${placeholders.join(", ")}`}</Notice>}
              {boxes.length > 0 && <Notice kind="info">{`Shipment detail boxes in this template: ${boxes.map(label).join(", ")}. You fill these in on the Send emails page.`}</Notice>}
            </div>
          </Panel>

          {!sig && (
            <Panel id="fieldTools" title="Words that fill themselves in" sub="Click where you want it in the email, then press one.">
              <dl className="space-y-3 text-[13px]">
                <InsertRow name="For each carrier">{["{port}", "{service}", "{name|there}", "{email}"].map(insert)}</InsertRow>
                <InsertRow name="For each customer">{["{first_name|there}", "{company|your organization}", "{group}"].map(insert)}</InsertRow>
                <InsertRow name="Your signature">{insert("{signature}")}<span className="text-muted-foreground">only if it should not be at the end</span></InsertRow>
                <InsertRow name="Shipment detail">
                  <Input className="h-8 w-44" aria-label="Name of the detail" autoComplete="off" placeholder="e.g. delivery, weight" value={newField.name}
                    onChange={(e) => setNewField({ ...newField, name: e.target.value })} onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); insertField(); } }} />
                  <label className="flex items-center gap-2" title="The box may be left empty; then the whole line is left out of the email">
                    <Checkbox checked={newField.optional} onCheckedChange={(v) => setNewField({ ...newField, optional: v === true })} />may be empty</label>
                  <Button type="button" variant="outline" size="sm" onMouseDown={keepSel} onClick={insertField}>Insert</Button>
                </InsertRow>
              </dl>
              <More title="How do these work?" className="mt-4">
                <Prose>
                  <ul>
                    <li><code>{"{delivery}"}</code> becomes a box on the Send emails page, which you fill in for each shipment.</li>
                    <li><code>{"{notes|}"}</code> is an <b>optional</b> box: leave it empty and that whole line (or table row) is
                      left out of the email.</li>
                    <li><code>{"{pickup_date|ASAP}"}</code> is optional too: left empty, the email says "ASAP".</li>
                    <li><code>{"{port}"}</code> becomes "Savannah, GA", <code>{"{service}"}</code> becomes "Hazmat".</li>
                    <li><code>{"{name}"}</code> is the carrier's name when known (often blank), so write{" "}
                      <code>{"Hi {name|there},"}</code> to get "Hi there," when there is no name.</li>
                    <li>For customers, <code>{"{first_name|there}"}</code> is the contact's first name and{" "}
                      <code>{"{company|your organization}"}</code> the company, each with a fallback for when it is not known.</li>
                    <li><code>{"{signature}"}</code> puts your signature at that spot, for example above a small-print line at
                      the bottom. Without it, your signature goes at the very end of the email.</li>
                  </ul>
                </Prose>
              </More>
            </Panel>
          )}

          {!sig && loaded && (
            <Panel id="tplFilesBox" title="Files always attached" sub="For example your rate sheet or company profile. Up to 3 MB in total."
              actions={<Button type="button" variant="outline" size="sm" onClick={() => fileInput.current?.click()}><Plus />Add a file</Button>}>
              {files.length ? (
                <div className="flex flex-wrap gap-2">
                  {files.map((f) => (
                    <FileChip key={f.name} name={f.name} size={f.size} onRemove={async () => {
                      const r = await post<{ files: FileInfo[] }>("/api/template-file/remove", { name: loaded, file: f.name });
                      setFiles(r.files);
                      bump("templates");
                    }} />
                  ))}
                </div>
              ) : <Hint>No files yet.</Hint>}
              <input type="file" multiple className="hidden" ref={fileInput}
                onChange={(e) => { const list = [...(e.target.files || [])]; e.target.value = ""; addFiles(list); }} />
            </Panel>
          )}
        </div>
      </div>
    </>
  );
}

const Item = ({ on, title, onClick, children }: { on: boolean; title?: string; onClick: () => void; children: ReactNode }) => (
  <button type="button" title={title} aria-current={on ? "true" : undefined} onClick={onClick}
    className={cn("flex w-full items-center gap-2 rounded-md px-2.5 py-1.5 text-left outline-none transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50",
      on ? "bg-card font-medium text-foreground shadow-[0_0_0_1px_var(--border),0_1px_2px_rgb(15_23_42/0.06)]" : "text-foreground/70 hover:bg-foreground/5 hover:text-foreground")}>
    {children}
  </button>
);

const InsertRow = ({ name, children }: { name: string; children: ReactNode }) => (
  <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5"><dt className="w-32 shrink-0 text-muted-foreground">{name}</dt>
    <dd className="flex min-w-0 flex-wrap items-center gap-2">{children}</dd></div>
);

const Sep = () => <span className="mx-1 h-5 w-px bg-border" aria-hidden="true" />;

const Tool = ({ title, onClick, children }: { title: string; onClick: () => void; children: ReactNode }) => (
  <Button type="button" variant="ghost" size="icon-sm" title={title} aria-label={title} onMouseDown={keepSel} onClick={onClick}
    className="text-foreground/80 hover:bg-foreground/8">{children}</Button>
);

// Font and Size: a small menu that gives the cursor back to the text
function Pick({ text, items, onPick, look }:
  { text: string; items: string[][]; onPick: (v: string) => void; look?: (v: string) => { fontFamily: string } }) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button type="button" variant="ghost" size="sm" className="gap-1 px-2 text-foreground/80 hover:bg-foreground/8">{text}<ChevronDown className="size-3.5 opacity-60" /></Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" onCloseAutoFocus={(e) => e.preventDefault()}>
        {items.map(([value, title, size]) => <DropdownMenuItem key={value} className={size} style={look?.(value)} onSelect={() => onPick(value)}>{title}</DropdownMenuItem>)}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

// A colour picker that applies the colour once it is chosen (not while dragging around the picker).
function ColorTool({ title, initial, onPick, children }: { title: string; initial: string; onPick: (v: string) => void; children: ReactNode }) {
  const ref = useRef<HTMLInputElement>(null);
  const pick = useRef(onPick);
  pick.current = onPick;
  const [color, setColor] = useState(initial);
  useEffect(() => {
    const el = ref.current!;
    const done = () => { setColor(el.value); pick.current(el.value); };
    el.addEventListener("change", done);
    return () => el.removeEventListener("change", done);
  }, []);
  return (
    <label title={title} className="relative grid size-8 cursor-pointer place-items-center rounded-md text-foreground/80 hover:bg-foreground/8 has-focus-visible:ring-[3px] has-focus-visible:ring-ring/50">
      <span className="flex flex-col items-center gap-0.5">{children}<span className="h-[3px] w-4 rounded-full ring-1 ring-black/10" style={{ background: color }} /></span>
      <input type="color" aria-label={title} defaultValue={initial} ref={ref} className="absolute inset-0 size-full cursor-pointer opacity-0" />
    </label>
  );
}
