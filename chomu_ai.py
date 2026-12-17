"""Chomu's AI brain (optional): Claude, Anthropic's AI, for normal conversation and for what Chomu's own rules do not
understand. It does nothing until all three are true:
  1. the anthropic package is installed (pip install anthropic),
  2. you are signed in to an Anthropic (Claude Console) account: `ant auth login`, or a key pasted in Settings,
  3. you switched on "Talk like an AI" in Chomu's settings.
What goes to Anthropic then: what you say to Chomu and his answers, today's numbers, the state of your sends, and the
names of your ports, customer groups and templates (with how many addresses each). No email address from your lists.
Each answer is billed to that account, roughly 1 to 3 US cents.

Claude only chooses what to do. The page then does it with its own buttons, so the same confirmation boxes apply as
when you click: nothing here can send an email."""
import os
import re
import threading
import time
from pathlib import Path

try:
    import anthropic
except ImportError:  # not installed: the AI brain is simply not there
    anthropic = None

MODEL = "claude-opus-5-5"
KEEP_MINUTES = 10           # a conversation is remembered this long after the last thing said
MAX_MESSAGES = 40           # then it starts afresh (a new conversation, not an edited one)
TIMEOUT = 40
LANG_NAMES = {"en": "English", "hi": "Hindi, in Devanagari letters", "pa": "Punjabi, in Gurmukhi letters"}
PAGES = {"send": "Send emails", "history": "History", "templates": "Templates & signature", "list": "Carrier list",
         "customers": "Customer list", "unsub": "Bounced & do-not-email", "settings": "Settings"}

SYSTEM = """You are Chomu, the cheerful young helper inside Carrier Mailer, a desktop program a freight broker uses to \
email trucking carriers (listed by port) and customers (listed in groups). You talk with the broker by voice.

How you talk:
- Your words are read out loud, so answer in one to three short, natural sentences. No lists, no markdown, no emoji.
- Be warm and a little playful, like a bright kid who loves helping, but get to the point.
- Reply in the language the note at the end of each turn names, even when the broker mixes in English words.
- Keep names of ports, groups, templates and companies as they are written.

What you can do, with the tools:
- Set up a send to carriers at a port, to customer groups, or a follow-up of an earlier send; fill in the shipment \
details (delivery, equipment, commodity, weight and the like); show the preview; open the send confirmation; send the \
broker a test; pause, continue or stop a send; add a carrier or customer; add an address to the do-not-email list; \
check for bounces; open a page or a template; change the language; search the web or open Google.
- Use only port, group and template names from the lists you are given. If what was said could be several of them, \
or none, ask which one.
- When a template has shipment detail boxes that are still empty, ask for them, one or two at a time, and fill them \
in with fill_details as the broker answers.

Safety, always:
- You cannot send an email yourself. set_up_send and send_now only open a confirmation box on the screen, and only the \
broker's click starts a send. Say so plainly: "press Send on the screen". The same goes for continuing or stopping a \
send, a test email, adding someone and the do-not-email list. Pausing happens at once.
- Never invent facts about companies (phone numbers, MC or DOT numbers, owners). Use web_search, and say when you \
could not find something.
- You never delete anything. For that, the broker uses the page itself."""


def _details_schema():
    return {"type": "array", "description": "Shipment details for the template's boxes, e.g. delivery, equipment, "
            "commodity, weight, shipment_type, ready_date, notes.",
            "items": {"type": "object", "additionalProperties": False, "required": ["field", "value"],
                      "properties": {"field": {"type": "string", "description": "The box name, e.g. delivery"},
                                     "value": {"type": "string", "description": "As it should appear in the email, "
                                               "e.g. 'Atlanta, GA 30336', \"40' HC\", '42,000 lbs'"}}}}


def _tool(name, description, props=None, required=None):
    return {"name": name, "description": description, "strict": True,
            "input_schema": {"type": "object", "additionalProperties": False, "properties": props or {},
                             "required": required if required is not None else list(props or {})}}


LANE = {"type": "string", "enum": ["carriers", "customers", "any"]}
TOOLS = [
    _tool("set_up_send", "Fill in the Send page for a send and show its preview. With send_now true, the page then "
          "asks the broker on the screen to confirm; nothing goes out without that click.",
          {"audience": {"type": "string", "enum": ["carriers", "customers", "follow_up"]},
           "port": {"type": "string", "description": "For carriers: one port name from the list, else ''"},
           "groups": {"type": "array", "items": {"type": "string"}, "description": "For customers: group names from "
                      "the list; empty for all groups"},
           "template": {"type": "string", "description": "A template name from the list, or '' for the usual one"},
           "details": _details_schema(),
           "send_now": {"type": "boolean", "description": "true when the broker asked to send, false to only prepare"}}),
    _tool("fill_details", "Fill in shipment details on the Send page (the boxes of the chosen template).",
          {"details": _details_schema()}),
    _tool("preview", "Show the preview of what is set up on the Send page."),
    _tool("send_now", "Open the confirmation box for what is set up on the Send page. The broker clicks to send."),
    _tool("send_test", "Open the box for sending one test of the set-up email to the broker."),
    _tool("pause_send", "Pause a send that is going out. Happens at once.", {"lane": LANE}),
    _tool("continue_send", "Open the box to continue a paused or unfinished send.", {"lane": LANE}),
    _tool("stop_send", "Open the box to stop a send for good.", {"lane": LANE}),
    _tool("add_to_do_not_email", "Open the box to add an address to the do-not-email list.",
          {"email": {"type": "string"}}),
    _tool("add_carrier", "Open the box to add a carrier's email address at a port from the list.",
          {"email": {"type": "string"}, "port": {"type": "string"}}),
    _tool("add_customer", "Open the box to add a customer's email address to a customer group from the list.",
          {"email": {"type": "string"}, "group": {"type": "string"}}),
    _tool("check_bounces", "Check the mailbox for bounced emails and replies."),
    _tool("open_page", "Open one of Carrier Mailer's pages.", {"page": {"type": "string", "enum": list(PAGES)}}),
    _tool("open_template", "Open a template to read or edit it.", {"name": {"type": "string"}}),
    _tool("set_language", "Change the language Chomu listens and speaks in.",
          {"lang": {"type": "string", "enum": ["en", "hi", "pa"]}}),
    _tool("web_search", "Search the web, for facts about a company or anything current. Returns what was found.",
          {"query": {"type": "string"}}),
    _tool("google", "Open normal Google results in the broker's browser.", {"query": {"type": "string"}}),
]
SERVER_TOOLS = ("web_search", "google")

_lock = threading.Lock()
_chat = {"messages": [], "at": 0.0, "lists": "", "open": []}  # open: a page command waiting for its outcome
_outcome = {"text": ""}


class AIError(Exception):
    pass


# ------------------------------------------------------------------ is it there?
def _key():
    import assistant  # here, not at the top: assistant imports this module
    return assistant.load_keys().get("anthropic", "")


def _signed_in():
    """A key in Settings, one in the environment, or a sign-in with `ant auth login`."""
    if _key() or os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    for d in (Path.home() / ".config" / "anthropic", Path(os.environ.get("APPDATA", "")) / "anthropic"):
        try:
            if d.is_dir() and any(d.iterdir()):
                return True
        except OSError:
            pass
    return False


def status():
    """For Settings: whether the AI brain can be switched on, and what is missing."""
    installed = anthropic is not None
    signed = installed and _signed_in()
    return {"installed": installed, "signed_in": signed, "ready": installed and signed, "model": MODEL}


def ready():
    return anthropic is not None and _signed_in()


def note_outcome(text):
    """What the page said after carrying out Claude's last command ("Sending to 6 carriers now")."""
    _outcome["text"] = str(text)[:400]


def forget():
    with _lock:
        _chat.update(messages=[], at=0.0, lists="", open=[])


# ------------------------------------------------------------------ what Claude is told
def _lists(facts):
    """The names Claude may use. They change seldom, so they are kept with the instructions (cached)."""
    ports = facts.ports()
    groups = facts.groups()
    tpl = []
    for name in facts.templates():
        boxes = ""
        if hasattr(facts, "fields"):
            try:
                f = facts.fields(name)
                boxes = ", ".join(x["name"] + ("" if not x.get("optional") else " (optional)") for x in f)
            except Exception:  # noqa: BLE001 - a template that cannot be read: its name is enough
                boxes = ""
        tpl.append(f"{name}" + (f" [boxes: {boxes}]" if boxes else ""))
    return ("Ports (carrier addresses at each): " + "; ".join(f"{p['name']} ({p['count']})" for p in ports) + "\n"
            "Customer groups (addresses in each): " + ("; ".join(f"{g['name']} ({g['count']})" for g in groups)
                                                       or "none yet") + "\n"
            "Templates: " + "; ".join(tpl))


def _now(facts, lang, pending):
    sent, cap = facts.today()
    lines = [f"Reply in {LANG_NAMES.get(lang, 'English')}.", f"Emails sent today: {sent:,} of the daily limit {cap:,}."]
    name = facts.first_name() if hasattr(facts, "first_name") else ""
    if name:
        lines.append(f"The broker's first name: {name}.")
    for lane, j in (facts.jobs() or {}).items():
        if not j:
            continue
        if j.get("running"):
            state = "paused" if j.get("paused") else "sending now"
            lines.append(f"Send to {lane}: {state}, {j.get('sent', 0):,} of {j.get('total', 0):,} done.")
        elif j.get("resumable"):
            lines.append(f"Send to {lane}: stopped part way ({j.get('sent', 0):,} sent, {j.get('left', 0):,} left); "
                         "it can be continued.")
    if pending:
        missing = ", ".join(pending["labels"].get(n, n) for n in pending["missing"]) or pending["field"]
        lines.append(f"The Send page is waiting for these shipment details: {missing}. Chomu just asked for "
                     f"{pending['labels'].get(pending['field'], pending['field'])}.")
    return " ".join(lines)


# ------------------------------------------------------------------ talking to Claude
def _client():
    key = _key()
    # the SDK finds `ant auth login` or ANTHROPIC_API_KEY by itself; a key from Settings is passed in
    return anthropic.Anthropic(api_key=key, timeout=TIMEOUT, max_retries=1) if key else \
        anthropic.Anthropic(timeout=TIMEOUT, max_retries=1)


def _ask_claude(client, lists, messages):
    return client.beta.messages.create(
        model=MODEL,
        max_tokens=16000,
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
        output_config={"effort": "low"},  # a quick spoken answer
        system=[{"type": "text", "text": SYSTEM},
                {"type": "text", "text": lists, "cache_control": {"type": "ephemeral"}}],
        tools=TOOLS,
        tool_choice={"type": "auto", "disable_parallel_tool_use": True},
        messages=messages,
    )


def reply(question, facts, lang="en", pending=None):
    """Chomu's answer from Claude: {"say", "kind", "action"?, "go"?, "ai": True}."""
    if not ready():
        return {"say": "My AI brain isn't set up yet. See Settings, under Chomu.", "kind": "problem", "ai": True}
    try:
        lists = _lists(facts)
        with _lock:
            return _reply(question, facts, lang, pending, lists)
    except AIError as e:
        forget()
        return {"say": str(e), "kind": "problem", "ai": True}
    except Exception as e:  # noqa: BLE001 - the SDK's errors, in plain words
        forget()
        return {"say": _problem(e), "kind": "problem", "ai": True}


def _reply(question, facts, lang, pending, lists):
    now = time.time()
    if now - _chat["at"] > KEEP_MINUTES * 60 or len(_chat["messages"]) > MAX_MESSAGES or _chat["lists"] != lists:
        _chat.update(messages=[], lists=lists, open=[])
    _chat["at"] = now
    content = [{"type": "tool_result", "tool_use_id": tid, "content": _outcome["text"] or "Handed to the page; no result reported yet."} for tid in _chat["open"]]
    _chat["open"] = []
    _outcome["text"] = ""
    content.append({"type": "text", "text": question})
    messages = list(_chat["messages"]) + [{"role": "user", "content": content},
                                          {"role": "system", "content": _now(facts, lang, pending)}]
    client = _client()
    out = None
    for _round in range(4):  # a web search, then the answer; or a name that needs fixing, then the command
        resp = _ask_claude(client, lists, messages)
        messages.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason == "refusal":
            out = {"say": "Sorry, I can't help with that one.", "kind": "chat"}
            break
        text = " ".join(b.text for b in resp.content if b.type == "text").strip()
        uses = [b for b in resp.content if b.type == "tool_use"]
        if not uses:
            out = {"say": text or "Okay.", "kind": "chat"}
            break
        use = uses[0]
        if use.name in SERVER_TOOLS:
            result, is_error = _server_tool(use.name, use.input)
            messages.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": use.id,
                                                          "content": result, "is_error": is_error}]})
            continue
        r, problem = _page_command(use.name, use.input, facts)
        if problem:
            messages.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": use.id,
                                                          "content": problem, "is_error": True}]})
            continue
        _chat["open"] = [use.id]  # its outcome comes with the next thing you say
        out = {**r, "say": text or r.get("say") or "Okay."}
        break
    if out is None:
        out = {"say": "Sorry, I got muddled. Could you say that again?", "kind": "chat"}
        messages = messages[:len(_chat["messages"])]  # start this turn afresh next time
        _chat["open"] = []
    _chat["messages"] = messages
    return {**out, "ai": True}


def _problem(e):
    """The SDK's errors in plain words (anything else: a plain "say that again")."""
    if anthropic is None:
        return "My AI brain isn't installed."
    if isinstance(e, anthropic.AuthenticationError):
        return "My AI brain couldn't sign in to Anthropic. Sign in again, or check the key in Settings."
    if isinstance(e, anthropic.PermissionDeniedError):
        return "The Anthropic account doesn't allow this. Check it on the Claude Console."
    if isinstance(e, anthropic.RateLimitError):
        return "My AI brain is busy, or the account's limit is reached. Try again in a minute."
    if isinstance(e, anthropic.BadRequestError):
        msg = getattr(e, "message", "") or ""
        if "credit" in msg.lower() or "balance" in msg.lower():
            return "The Anthropic account has no credit left. Add some on the Claude Console."
        return "My AI brain didn't understand that request. Try saying it another way."
    if isinstance(e, anthropic.APIStatusError):
        return "Anthropic's service had a problem. Try again in a moment."
    if isinstance(e, anthropic.APIConnectionError):
        return "I can't reach Anthropic. Check the internet connection."
    return "Sorry, I got muddled. Could you say that again?"


# ------------------------------------------------------------------ carrying out what Claude chose
def _server_tool(name, inp):
    import assistant
    query = " ".join(str(inp.get("query") or "").split())[:assistant.MAX_QUESTION]
    if not query:
        return "No query given.", True
    try:
        if name == "google":
            assistant.google(query)
            return "Google results are open in the broker's browser.", False
        found = assistant.search(query)
    except assistant.NeedsKey:
        return ("Web search is not set up (no Tavily key). You can open Google for the broker with the google tool "
                "instead."), True
    except assistant.AssistantError as e:
        return str(e), True
    parts = []
    if found.get("answer"):
        parts.append("Answer: " + found["answer"])
    for r in found.get("results", [])[:4]:
        parts.append(f"{r.get('title', '')} ({r.get('site', '')}): {r.get('text', '')[:500]}")
    return "\n".join(parts) or "Nothing found.", False


def _values(details):
    import chomu_details
    out = {}
    for d in details or []:
        f = str(d.get("field") or "").strip().lower().replace(" ", "_")
        v = str(d.get("value") or "").strip()[:200]
        if re.fullmatch(r"[a-z][a-z0-9_]{0,40}", f) and v:
            out[f] = chomu_details.tidy(f, v) or v
    return out


def _page_command(name, inp, facts):
    """(reply for the page, None), or (None, what to tell Claude when a name is not right)."""
    import assistant
    lane = inp.get("lane")
    lane = lane if lane in ("carriers", "customers") else None
    simple = {"preview": ({"do": "preview"}, "send"), "send_now": ({"do": "send"}, "send"),
              "send_test": ({"do": "test"}, "send"), "check_bounces": ({"do": "check_bounces"}, "unsub"),
              "pause_send": ({"do": "pause", "lane": lane}, None), "continue_send": ({"do": "continue", "lane": lane}, None),
              "stop_send": ({"do": "stop", "lane": lane}, None)}
    if name in simple:
        action, go = simple[name]
        return {"kind": "do", "action": action, **({"go": go} if go else {})}, None
    if name == "fill_details":
        values = _values(inp.get("details"))
        if not values:
            return None, "No details given."
        return {"kind": "do", "action": {"do": "fill", "values": values}, "go": "send"}, None
    if name == "open_page":
        page = inp.get("page")
        if page not in PAGES:
            return None, f"Unknown page. Pages: {', '.join(PAGES)}."
        return {"kind": "go", "go": page}, None
    if name == "open_template":
        t = inp.get("name")
        if t not in facts.templates():
            return None, f"No template called {t}. Templates: {', '.join(facts.templates())}."
        return {"kind": "do", "action": {"do": "template", "name": t}, "go": "templates"}, None
    if name == "set_language":
        if inp.get("lang") not in ("en", "hi", "pa"):
            return None, "Unknown language."
        return {"kind": "do", "action": {"do": "language", "lang": inp["lang"]}}, None
    if name == "add_to_do_not_email":
        email = assistant.EMAIL_RE.fullmatch(str(inp.get("email") or "").strip().lower())
        if not email:
            return None, "That is not an email address. Ask the broker to spell it."
        return {"kind": "do", "action": {"do": "unsub", "email": email.group(0)}}, None
    if name in ("add_carrier", "add_customer"):
        who = "carrier" if name == "add_carrier" else "customer"
        r = assistant._add_one(who, str(inp.get("email") or ""), str(inp.get("port") or inp.get("group") or ""), facts)
        if r.get("kind") != "do":
            return None, r["say"]
        return r, None
    if name == "set_up_send":
        return _set_up(inp, facts)
    return None, f"Unknown tool {name}."


def _set_up(inp, facts):
    import assistant
    audience = inp.get("audience")
    template = inp.get("template") or None
    if template and template not in facts.templates():
        return None, f"No template called {template}. Templates: {', '.join(facts.templates())}."
    values = _values(inp.get("details"))
    send = inp.get("send_now") is True
    if audience == "follow_up":
        return {"kind": "do", "go": "send", "action": {"do": "setup", "audience": "follow_up", "send": send}}, None
    if audience == "carriers":
        port = str(inp.get("port") or "")
        hits = [p for p in facts.ports() if p["name"] == port] or assistant._pick(port, facts.ports())
        if len(hits) != 1:
            return None, (f"Port '{port}' is not one port from the list" +
                          (f" (could be: {', '.join(p['name'] for p in hits[:5])})" if hits else "") +
                          ". Ask the broker which port.")
        action = {"do": "setup", "audience": "carriers", "port": hits[0]["name"], "template": template, "send": send}
    elif audience == "customers":
        names = {g["name"] for g in facts.groups()}
        groups = [g for g in (inp.get("groups") or []) if isinstance(g, str)]
        wrong = [g for g in groups if g not in names]
        if wrong:
            return None, f"No customer group called {', '.join(wrong)}. Groups: {', '.join(sorted(names))}."
        if not names:
            return None, "There are no customer groups yet."
        action = {"do": "setup", "audience": "customers", "groups": groups or sorted(names), "template": template,
                  "send": send}
    else:
        return None, "Say carriers, customers or follow_up."
    if values:
        action["values"] = values
    return {"kind": "do", "go": "send", "action": action}, None
