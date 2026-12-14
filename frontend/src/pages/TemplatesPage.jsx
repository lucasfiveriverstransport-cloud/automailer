import { useEffect, useRef, useState } from "react";
import { useApp } from "../context.js";
import { BUILTIN, SIG, api, label, uploadHeaders } from "../lib.js";
import { BusyButton, FileChip, Notice, PageHead } from "../components/ui.jsx";

const NEW_TEMPLATE = "<div>Hi,</div><div><br></div><div>Please help me with your best rates for the shipment below.</div>" +
  "<div><br></div><div><b>PICK UP:</b> Port of {port}</div><div><br></div>";

// The editor is a plain editable box that the browser formats itself (bold, lists, pictures…).
// React never redraws what is inside it; the code below reads and writes it directly.
export default function TemplatesPage({ active }) {
  const { st, refresh, toast, guard, bump, editorRequest } = useApp();
  const editor = useRef(null);
  const savedRange = useRef(null);
  const pickedImg = useRef(null);
  const dirty = useRef(false);
  const opened = useRef(false);
  const handledRequest = useRef(null);
  const imgInput = useRef(null);
  const fileInput = useRef(null);
  const nameInput = useRef(null);
  const [loaded, setLoaded] = useState(null);       // SIG, a template name, or null for a new template
  const [wasText, setWasText] = useState(false);
  const [name, setName] = useState("");
  const [subject, setSubject] = useState("");
  const [files, setFiles] = useState([]);
  const [text, setText] = useState("");             // the editor's words, for the warnings under it
  const [link, setLink] = useState(null);           // the "Add a link" box: null, or what is typed in it
  const [newField, setNewField] = useState({ name: "", optional: false });
  const sig = loaded === SIG;
  const names = st ? st.templates : [];

  const changed = () => { dirty.current = true; setText(editor.current.innerText); };
  const confirmDiscard = () => !dirty.current || window.confirm("You have unsaved changes in the editor. Discard them?");

  async function openEditor(key) {
    if (!confirmDiscard()) return;
    if (key === SIG) {
      const { body } = await api("/api/signature");
      editor.current.innerHTML = body;
      setLoaded(SIG); setWasText(false);
    } else {
      const t = await api(`/api/template?name=${encodeURIComponent(key)}`);
      editor.current.innerHTML = t.body;
      setLoaded(t.name); setWasText(t.was_text); setName(t.name); setSubject(t.subject); setFiles(t.files || []);
    }
    dirty.current = false; pickedImg.current = null; savedRange.current = null;
    setText(editor.current.innerText);
    setLink(null);
  }

  // open a template the first time this tab is shown, or the one asked for from the Send page
  useEffect(() => {
    if (!st) return;
    if (editorRequest && editorRequest.n !== handledRequest.current) {
      handledRequest.current = editorRequest.n;
      opened.current = true;
      openEditor(editorRequest.name).catch((e) => toast(e.message, true));
    } else if (active && !opened.current) {
      opened.current = true;
      openEditor(names.includes("rate_request") ? "rate_request" : (names[0] || SIG)).catch((e) => toast(e.message, true));
    }
  }, [active, editorRequest, st]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    document.execCommand("defaultParagraphSeparator", false, "div");
    // keep the editor's selection while toolbar controls are used
    const keep = () => {
      const s = document.getSelection();
      if (s.rangeCount && editor.current && editor.current.contains(s.anchorNode)) savedRange.current = s.getRangeAt(0).cloneRange();
    };
    const leave = (e) => { if (dirty.current) { e.preventDefault(); e.returnValue = ""; } };
    document.addEventListener("selectionchange", keep);
    window.addEventListener("beforeunload", leave);
    return () => { document.removeEventListener("selectionchange", keep); window.removeEventListener("beforeunload", leave); };
  }, []);

  function exec(cmd, value = null) {
    editor.current.focus();
    if (savedRange.current) {
      const s = document.getSelection();
      s.removeAllRanges();
      s.addRange(savedRange.current);
    }
    // plain <b>/<i>/<u>/<font> tags (what Outlook itself writes); highlight needs CSS
    document.execCommand("styleWithCSS", false, cmd === "hiliteColor");
    document.execCommand(cmd, false, value);
    changed();
  }

  async function insertImageFile(file) {
    if (!/^image\/(png|jpe?g|gif)$/.test(file.type)) throw new Error("Use a PNG, JPG or GIF picture.");
    if (file.size > 400 * 1024) throw new Error("That picture is bigger than 400 KB. Please use a smaller logo image.");
    const url = await new Promise((resolve, reject) => {
      const r = new FileReader(); r.onload = () => resolve(r.result); r.onerror = reject; r.readAsDataURL(file);
    });
    const img = await new Promise((resolve) => { const i = new Image(); i.onload = () => resolve(i); i.onerror = () => resolve(null); i.src = url; });
    const width = Math.min(img ? img.naturalWidth : 200, sig ? 220 : 480);
    exec("insertHTML", `<img src="${url}" width="${width}" alt="">`);
  }
  function resizePicked(factor) {
    const img = pickedImg.current;
    if (!img || !editor.current.contains(img)) { toast("Click a picture in the text first, then use Pic − or Pic +.", true); return; }
    img.setAttribute("width", Math.max(40, Math.min(700, Math.round((img.width || 200) * factor))));
    img.removeAttribute("height");
    dirty.current = true;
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

  const newTemplate = () => {
    if (!confirmDiscard()) return;
    opened.current = true;
    setLoaded(null); setWasText(false); setName(""); setSubject(""); setFiles([]); setLink(null);
    editor.current.innerHTML = NEW_TEMPLATE;
    dirty.current = false;
    setText(editor.current.innerText);
    setTimeout(() => nameInput.current?.focus(), 0);
  };

  const save = async () => {
    if (pickedImg.current) { pickedImg.current.classList.remove("picked"); pickedImg.current = null; }
    if (sig) {
      const res = await api("/api/signature", { method: "POST", body: { body: editor.current.innerHTML } });
      editor.current.innerHTML = res.body;
      dirty.current = false;
      setText(editor.current.innerText);
      await refresh();
      bump("preview");
      toast(res.body ? "Signature saved. It goes under every email." : "Signature removed.");
      return;
    }
    const body = { name: name.trim(), subject, body: editor.current.innerHTML, old_name: loaded };
    let res;
    try {
      res = await api("/api/template", { method: "POST", body });
    } catch (e) {
      // another template already has this name: replace it only if you say so
      if (!(e.data && e.data.exists)) throw e;
      if (!window.confirm(`${e.message}

OK replaces it. Cancel keeps it, so you can choose another name.`)) {
        nameInput.current?.focus();
        return;
      }
      res = await api("/api/template", { method: "POST", body: { ...body, replace: true } });
    }
    editor.current.innerHTML = res.body;
    dirty.current = false;
    setLoaded(res.name); setWasText(false); setName(res.name); setFiles(res.files || []);
    setText(editor.current.innerText);
    await refresh();
    bump("templates");
    toast(`Template "${res.name}" saved.`);
  };

  const addFiles = guard(async (list) => {
    let latest = null;
    for (const file of list) {
      if (file.size > 3 * 1024 * 1024) throw new Error(`${file.name} is too big: attachments must add up to 3 MB or less.`);
      const r = await api(`/api/template-file?name=${encodeURIComponent(loaded)}`, { method: "POST", raw: file, headers: uploadHeaders(file) });
      latest = r.files;
    }
    if (latest) setFiles(latest);
    bump("templates");
  });

  // the warnings under the editor
  const all = text + (sig ? "" : "\n" + subject);
  const placeholders = [...new Set(all.match(/\[(?:your|company)[^\]]*\]/gi) || [])];
  const boxes = sig ? [] : [...new Set([...all.matchAll(/\{([A-Za-z_][A-Za-z0-9_]*)(?:\|[^{}<>\n]*)?\}/g)].map((m) => m[1]).filter((f) => !BUILTIN.includes(f)))];

  const keepSel = (e) => e.preventDefault();  // pressing a toolbar button must not take the cursor out of the text
  const Tool = ({ cmd, act, title, children }) => (
    <button type="button" title={title} onMouseDown={keepSel} onClick={act || (() => exec(cmd))}>{children}</button>
  );
  const Insert = ({ text: t }) => <button className="btn small" type="button" onMouseDown={keepSel} onClick={() => exec("insertText", t)}>{t}</button>;

  return (
    <>
      <PageHead title="Templates & signature" sub="The emails you send, and the signature that goes under them." />
      <div className="card">
        <div className="tpl-layout">
          <div>
            <div className="tpl-list" id="tplList">
              <button type="button" className={loaded === SIG ? "active" : ""} onClick={guard(() => openEditor(SIG))}>✒ My signature</button>
              <div className="hint" style={{ margin: "12px 0 4px 10px" }}>Templates</div>
              {names.map((n) => (
                <button key={n} type="button" className={n === loaded ? "active" : ""} onClick={guard(() => openEditor(n))}>{n}</button>
              ))}
            </div>
            <button className="btn small" type="button" style={{ marginTop: 8 }} onClick={newTemplate}>+ New template</button>
          </div>
          <div>
            <h2>{sig ? "My signature" : loaded ? `Template: ${loaded}` : "New template"}</h2>
            {!sig && wasText && <Notice kind="info">This template was plain text. It is shown here as a formatted email; saving keeps it formatted.</Notice>}
            {sig && (
              <p className="hint" style={{ margin: "0 0 12px" }}>Your signature goes under every email (you can switch it off for a send).
                Put your sign-off, name, title, phone and MC number here. To add a logo, use <b>Picture</b> or paste an image.</p>
            )}
            {!sig && (
              <>
                <label className="field"><span>Template name</span>
                  <input type="text" maxLength={60} placeholder="e.g. rate_request" ref={nameInput} value={name}
                    onChange={(e) => { setName(e.target.value); dirty.current = true; }} />
                  <p className="hint">Changing the name saves a new copy and keeps the old one.</p>
                </label>
                <label className="field"><span>Subject</span>
                  <input type="text" placeholder="e.g. Rate request - Port of {port} - {equipment}" value={subject}
                    onChange={(e) => { setSubject(e.target.value); dirty.current = true; }} />
                </label>
              </>
            )}
            <div className="field"><span>{sig ? "Signature" : "Email text"}</span>
              <div className="toolbar" id="toolbar">
                <select title="Font" value="" onChange={(e) => e.target.value && exec("fontName", e.target.value)}>
                  <option value="">Font</option>
                  {["Calibri", "Arial", "Verdana", "Tahoma", "Georgia", "Times New Roman", "Courier New"].map((f) => <option key={f}>{f}</option>)}
                </select>
                <select title="Size" value="" onChange={(e) => e.target.value && exec("fontSize", e.target.value)}>
                  <option value="">Size</option>
                  <option value="2">Small</option><option value="3">Normal</option><option value="4">Large</option>
                  <option value="5">Larger</option><option value="6">Huge</option>
                </select>
                <span className="sep" />
                <Tool cmd="bold" title="Bold (Ctrl+B)"><b>B</b></Tool>
                <Tool cmd="italic" title="Italic (Ctrl+I)"><i>I</i></Tool>
                <Tool cmd="underline" title="Underline (Ctrl+U)"><u>U</u></Tool>
                <Tool cmd="strikeThrough" title="Strikethrough"><s>S</s></Tool>
                <ColorTool title="Text colour" text="A" initial="#c00000" onPick={(v) => exec("foreColor", v)} />
                <ColorTool title="Highlight" text="Mark" initial="#ffff00" onPick={(v) => exec("hiliteColor", v)} />
                <span className="sep" />
                <Tool cmd="insertUnorderedList" title="Bullet list">• List</Tool>
                <Tool cmd="insertOrderedList" title="Numbered list">1. List</Tool>
                <Tool cmd="justifyLeft" title="Align left">Left</Tool>
                <Tool cmd="justifyCenter" title="Center">Center</Tool>
                <span className="sep" />
                <Tool title="Add a link" act={() => setLink("")}>Link</Tool>
                <Tool title="Insert a picture, e.g. your logo" act={() => imgInput.current.click()}>Picture</Tool>
                <Tool title="Make the clicked picture smaller" act={() => resizePicked(0.8)}>Pic −</Tool>
                <Tool title="Make the clicked picture bigger" act={() => resizePicked(1.25)}>Pic +</Tool>
                <Tool cmd="removeFormat" title="Remove formatting from the selected text">Clear format</Tool>
              </div>
              <div id="editor" className="editor" contentEditable suppressContentEditableWarning spellCheck ref={editor}
                onInput={changed}
                onPaste={(e) => {
                  const file = [...((e.clipboardData && e.clipboardData.files) || [])].find((f) => f.type.startsWith("image/"));
                  if (file) { e.preventDefault(); guard(insertImageFile)(file); }
                }}
                onClick={(e) => {
                  if (pickedImg.current) pickedImg.current.classList.remove("picked");
                  pickedImg.current = e.target.tagName === "IMG" ? e.target : null;
                  if (pickedImg.current) pickedImg.current.classList.add("picked");
                }} />
              <input type="file" accept="image/png,image/jpeg,image/gif" className="hidden" ref={imgInput}
                onChange={(e) => { const f = e.target.files[0]; e.target.value = ""; if (f) guard(insertImageFile)(f); }} />
              {link !== null && (
                <div className="inline-form">
                  <input type="text" autoFocus placeholder="https://www.yourcompany.com  or  you@yourcompany.com" value={link}
                    onChange={(e) => setLink(e.target.value)}
                    // the Enter key must not go on into the email text (it would replace the selected words)
                    onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); addLink(); } }} />
                  <button className="btn small" type="button" onClick={addLink}>Add link</button>
                  <button className="btn small" type="button" onClick={() => setLink(null)}>Cancel</button>
                </div>
              )}
            </div>
            {!sig && (
              <div id="fieldTools">
                <div className="insert">Filled in for each carrier:
                  <Insert text="{port}" /><Insert text="{service}" /><Insert text="{name|there}" /><Insert text="{email}" />
                </div>
                <div className="insert">Filled in for each customer:
                  <Insert text="{first_name|there}" /><Insert text="{company|your organization}" /><Insert text="{group}" />
                </div>
                <div className="insert">Your signature goes here (optional):
                  <Insert text="{signature}" />
                </div>
                <div className="insert">Shipment detail box:
                  <input type="text" placeholder="e.g. delivery, weight" value={newField.name}
                    onChange={(e) => setNewField({ ...newField, name: e.target.value })} />
                  <label className="chip" style={{ padding: "3px 10px" }} title="The box may be left empty; then the whole line is left out of the email">
                    <input type="checkbox" checked={newField.optional} onChange={(e) => setNewField({ ...newField, optional: e.target.checked })} /> optional
                  </label>
                  <button className="btn small" type="button" onMouseDown={keepSel} onClick={insertField}>Insert</button>
                </div>
                <details className="hint">
                  <summary>How do these work?</summary>
                  <ul>
                    <li><code>{"{delivery}"}</code> becomes a box on the Send emails tab, which you fill in for each shipment.</li>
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
                </details>
              </div>
            )}
            <div id="tplWarn">
              {placeholders.length > 0 && <Notice kind="warn">{`Replace these with your real details before sending: ${placeholders.join(", ")}`}</Notice>}
              {boxes.length > 0 && <Notice kind="info">{`Shipment detail boxes in this template: ${boxes.map(label).join(", ")}. You fill these in on the Send emails tab.`}</Notice>}
            </div>
            {!sig && loaded && (
              <div className="field" id="tplFilesBox">
                <span>Files always attached with this template</span>
                <div className="chips">
                  {files.length ? files.map((f) => (
                    <FileChip key={f.name} name={f.name} size={f.size} onRemove={async () => {
                      const r = await api("/api/template-file/remove", { method: "POST", body: { name: loaded, file: f.name } });
                      setFiles(r.files);
                      bump("templates");
                    }} />
                  )) : <span className="hint" style={{ margin: 0 }}>No files yet.</span>}
                </div>
                <div className="actions">
                  <button className="btn small" type="button" onClick={() => fileInput.current.click()}>+ Add a file</button>
                  <span className="hint" style={{ margin: 0 }}>For example your rate sheet or company profile. Up to 3 MB in total.</span>
                </div>
                <input type="file" multiple className="hidden" ref={fileInput}
                  onChange={(e) => { const list = [...e.target.files]; e.target.value = ""; addFiles(list); }} />
              </div>
            )}
            <div className="actions">
              <BusyButton className="btn primary" busyText="Saving…" onClick={save}>{sig ? "Save signature" : "Save template"}</BusyButton>
            </div>
          </div>
        </div>
      </div>
    </>
  );
}

// A colour picker that applies the colour once it is chosen (not while dragging around the picker).
function ColorTool({ title, text, initial, onPick }) {
  const ref = useRef(null);
  const pick = useRef(onPick);
  pick.current = onPick;
  useEffect(() => {
    const el = ref.current;
    const done = () => pick.current(el.value);
    el.addEventListener("change", done);
    return () => el.removeEventListener("change", done);
  }, []);
  return <label title={title}>{text} <input type="color" defaultValue={initial} ref={ref} /></label>;
}
