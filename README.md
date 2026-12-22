# Carrier Mailer

Send emails to the carriers at a chosen port (and service type) from your own
Microsoft 365 (Outlook) or Google Workspace (Gmail) mailbox. Each carrier gets
their own email, and a copy lands in your **Sent** folder. Only Python's standard library is used, so there is
nothing to install with pip. (The screen is built with React, but the built page is
included, so running it needs nothing else.)

## Start here: the Carrier Mailer screen

Double-click the **Carrier Mailer** icon on the desktop (`Make Desktop Icon.bat` puts it
there, once). It opens in a window of its own, and closing that window stops the program;
while emails are going out it first asks whether to keep sending. Only this computer can
reach it.

The old way still works: double-click **`Start Carrier Mailer.bat`**. A black window opens
(keep it open; closing it stops the program) and the screen opens in your web browser at
<http://localhost:8765>.

Or from a terminal (PowerShell):

```
cd D:\test
python web_app.py
```

A plain step-by-step version for everyday users is in **`HOW TO START.txt`**.

| Tab | What you do there |
|---|---|
| **Send emails** | Choose **Carriers** (a port and services), **Customers** (one or more customer groups) or **Follow-up** (everyone from an earlier send who has not replied, after a few days). Pick a template, fill in the shipment details, attach files if needed, press **Preview**, send a test to yourself, then **Send** |
| **Templates & signature** | Write the email like in Outlook (bold, colours, fonts, lists, links, pictures), add shipment-detail boxes, attach files that always go with a template, and set up **My signature** |
| **History** | See every campaign: how many sent, failed, when. **Follow up** starts a follow-up of that campaign |
| **Customer list** | Drag in an Excel or CSV file of customers (messy is fine). Every sheet with email addresses becomes a group; tick the sheets to keep, rename them, then **add** or **replace**. Rows marked DND go on the do-not-email list. Add one customer by hand, download, undo |
| **Bounced & do-not-email** | The list of addresses that failed or bounced (taken off the carrier list automatically), **Put back** if one was a mistake; paste addresses that must never be emailed (unsubscribes) |
| **Carrier list** | Drag in an Excel or CSV file of carriers, check what was found, then **add** it to your list or **replace** the list (addresses that failed or bounced before are left out). Add one carrier by hand, download the list to edit in Excel, undo the last change |
| **Settings** | Choose Microsoft 365 or Google Workspace, its one-time app setup, sign in or out, daily limit, the assistant's keys and voice |
| **Chomu, the assistant** (round button, bottom right of every page) | Always on: say "Chomu" and ask about a company or give him a job (set up a send, pause it, add a carrier...). Sends still wait for your click. See **Chomu, the assistant** below |

The first time, the **Getting ready** box at the top lists what is still needed.
The rest of this file covers the same setup in more detail, plus the command-line
version for people who prefer typing.

## Files

| File | What it is |
|---|---|
| `HOW TO START.txt` | Short, plain guide: how to start it and send emails |
| `Make Desktop Icon.bat` | Double-click once to put the Carrier Mailer icon on the desktop |
| `desktop_app.py`, `carrier_mailer.ico` | The desktop app: runs `web_app.py` and shows it in a Microsoft Edge (or Chrome) window of its own |
| `app_window\` | That window's own browser data (its size, the last shipment details). Safe to delete while the app is closed |
| `Start Carrier Mailer.bat` | The old way: a black window, and the screen in your browser |
| `web_app.py`, `ui\index.html` | The screen (a small local web server and its page). `ui\index.html` is built from `frontend\`: do not edit it by hand |
| `frontend\` | The screen's source code (React and TypeScript). Only needed to change the screen; see **Changing the screen** below |
| `mailer.py` | Shared logic used by the screen and the command line |
| `assistant.py` | Chomu, the assistant: web search (Tavily), Google, and spoken commands (carried out by the page, `frontend/src/lib/chomu.ts`) |
| `chomu_lang.py` | Chomu in Hindi and Punjabi: understands both (and Hinglish) and translates his replies |
| `chomu_details.py` | Shipment details said out loud ("delivery Atlanta Georgia 30336, 40 high cube") turned into what goes in each box |
| `chomu_chat.py` | Chomu's small talk ("how are you?", jokes, the time), answered by him on this computer, free |
| `voice_id.py` | Voice ID: Chomu answers only your voice when you say his name (learn it in Settings > Chomu). Free, on this computer; adapted from OpenUltron (Apache 2.0), voice model WeSpeaker ResNet34 (CC BY 4.0, 26.5 MB, downloaded once, fingerprint checked). Needs `pip install onnxruntime` |
| `chomu_brain.py` | Chomu's free brain, OpenUltron's way of answering: when his own rules don't understand, a free AI carries on the conversation or turns what you said into one of his commands (which still need your click to send). Uses Ollama on this computer if installed (private), or a free key for NVIDIA, OpenRouter or Google AI Studio (Settings > Chomu). Off until one is set up |
| `chomu_tools.py` | Chomu's extras from OpenUltron: free DuckDuckGo web answers (no key), hiding card numbers, codes, passwords and keys in what he reads and writes down, his action log (Settings > Chomu), reminders ("remind me to call the carrier at 3", said out loud while Carrier Mailer is open), and instant volume/music commands |
| `frontend/src/lib/echo.ts` | Echo guard from OpenUltron: Chomu ignores his own voice coming back through the speakers |
| `frontend/src/lib/neuralOrb.ts`, `orbStates.ts` | Chomu's animated orb, from OpenUltron (Apache 2.0): it moves differently when he is idle, listening, thinking and speaking, and flashes when he hears his name |
| `extract_emails.py` | Reads the carrier spreadsheet and writes the two CSV files below |
| `customers.py` | Reads customer spreadsheets (any layout) into `customer_emails.csv` |
| `customer_emails.csv` | The customer list: group, email, contact name, company, city |
| `replies.json` | Who emailed you back and when (Microsoft 365), so follow-ups skip them |
| `carrier_emails.csv` | One row per port + service + email (the sender reads this) |
| `emails_by_port.csv` | One row per port with all its emails, for copy/paste |
| `carrier_list.xlsx` | The last Excel file used to replace the carrier list |
| `send_emails.py` | The command-line version: `ports`, `login`, `send` |
| `outlook_graph.py` | Microsoft sign-in and sending (Microsoft Graph API) |
| `gmail_api.py` | Google sign-in and sending (Gmail API) |
| `settings.ini` | Your app IDs, the pause between emails, the daily cap |
| `templates\` | Email templates (`rate_request.html`), plus a `<name>_files` folder for files always attached to that template |
| `signature.html` | Your signature, added under every email unless you switch it off for a send |
| `backup\` | Your original plain-text `rate_request` template |
| `unsubscribes.txt` | Addresses that are never emailed |
| `bad_emails.csv` | Every address that failed to send or bounced: date, email, what happened, reason, port, campaign, status |
| `backup\removed_carriers.csv` | The carrier-list rows taken out, so **Put back** can restore them |
| `bounce_check.json` | When the inbox was last checked for bounces |
| `send_log.db` | Every email sent or failed (a SQLite database; **History > Download every email** gives it as a file for Excel). An older `sent_log.csv` is moved in automatically and kept as `backup\sent_log_before_database.csv` |
| `previews\` | Created on each run: the full recipient list with a status per address |

## Changing the screen

The screen is written in React and TypeScript, styled with Tailwind CSS and
[shadcn/ui](https://ui.shadcn.com) parts (all free), and built into the single file
`ui\index.html`, which `web_app.py` serves. Using Carrier Mailer needs only Python;
Node.js is needed only to change the screen:

1. Install Node.js (LTS) from <https://nodejs.org> (one time).
2. In PowerShell: `cd D:\test\frontend`, then `npm install` (one time).
3. Change the files in `frontend\src`: `pages\` has one file per page, `components\shared.tsx`
   the parts every page uses, `components\ui\` the shadcn/ui parts, `styles.css` the colours
   (light and dark), `lib\types.ts` what `web_app.py` sends.
4. Run `npm run build`. It checks the code for mistakes first, then rewrites `ui\index.html`.
5. Press F5 on the Carrier Mailer page. No restart is needed, unless `web_app.py` changed too.

Commit `frontend\` (without `node_modules\` and `dist\`, which are ignored) together
with the rebuilt `ui\index.html`.

## Checking that everything still works

After changing the program, run the checks (they need only Python):

```
cd D:\test
python tests\test_carrier_mailer.py
```

They copy only the program to a temporary folder and use a pretend mailbox: no email can go out, your
lists are not opened, and a Carrier Mailer that is running is left alone. The last line should say `OK`.

## Not on GitHub (kept on your computer only)

The GitHub copy has only the program. These stay private, listed in
`.gitignore`: the carrier lists (`carrier_emails.csv`, `emails_by_port.csv`,
`*.xlsx`), `send_log.db` (and the older `sent_log.csv`), `previews\`, `unsubscribes.txt`, `bad_emails.csv`,
`bounce_check.json`, `customer_emails.csv`, `replies.json`, `settings.ini`
(Microsoft and Google app codes), `signature.html`, `backup\`, files attached to templates,
`unfinished_sends\`, `errors.log` and `customer_link.json` (where your linked customer
Excel file is saved). Chomu's Tavily key is not in the folder at all: it is kept in
`%LOCALAPPDATA%\carrier-mailer\assistant_keys.json`, next to the sign-in file.

To set it up on another computer after downloading the code:

1. Install Python 3 (python.org), then double-click `Start Carrier Mailer.bat`.
2. **Carrier list** page: add the carrier Excel or CSV file. **Settings** page: choose Microsoft or Google, paste its two codes,
   and sign in.
3. **Templates & signature** page: set up **My signature** again.

## Chomu, the assistant

The round button at the bottom right of every page. Chomu only speaks to answer you; he never talks on his own.

**Talking to Chomu:**

1. Click the round button at the bottom right. Chomu's window opens.
2. Press the **microphone** button next to the question box and ask, for example "Who owns ABC Trucking?".
   The first time, Edge asks whether Carrier Mailer may use the microphone: choose **Allow**.
3. He answers on screen and out loud. Or just type the question and press Enter.

**Chomu is always on.** Whenever Carrier Mailer is open he listens for his name (a green dot on his round button shows
it), on any page. Say "Chomu, who owns ABC Trucking?", or just "Chomu", wait for "Yes?", and ask. His answer is said
out loud and shown in a small bubble above his round button, so his chat window does not need to be open (**Open chat**
in the bubble shows everything said so far). To switch listening off, click his round button and turn off
**Answer when I say "Chomu"**; that is remembered.
If he does not answer to his name, **Settings > Chomu > Check he hears his name** shows what Edge heard, and
**Answer to this too** teaches him that. While this is on, the microphone stays on whenever Carrier Mailer is open
and Microsoft's speech service hears what is said near it (only sentences with his name are used), so switch it
off when you don't need it.

**Hindi and Punjabi.** Pick **Language** in his window (or in **Settings > Chomu**): English, हिंदी or ਪੰਜਾਬੀ. He then
listens in that language (English words mixed in are understood too), answers to "चोमू" / "ਚੋਮੂ", and replies in it:
"चोमू, सवाना के कैरियर्स को रेट रिक्वेस्ट भेजो", "आज कितने ईमेल गए", "ਸੈਂਡ ਰੋਕ ਦਿਓ", "ਅੱਜ ਕਿੰਨੀਆਂ ਈਮੇਲਾਂ ਗਈਆਂ".
You can also say "speak Hindi", "पंजाबी में बात करो" or "English में बात करो". Port, group and template names are
matched by how they sound, and only when one clearly fits; otherwise he asks, as in English. He speaks Hindi with
Edge's free Hindi voice (Swara, or Madhur in Settings); Edge has no Punjabi voice, so Punjabi is read by the Hindi
voice. Searches (Google and Tavily) always go out in English: "एबीसी ट्रकिंग का मालिक कौन है" is looked up as "who ABC
trucking owner". Answers found on the web stay in the language the web gives them. Every command keeps the same on-screen
confirmation as in English (`chomu_lang.py` turns Hindi and Punjabi into the English commands).

- **Chat with him**: "how are you?", "what's up?", "tell me a joke", "what time is it?", "good night", "कैसे हो",
  "ਕੀ ਹਾਲ ਹੈ". He answers himself, on this computer, for free. Something he doesn't understand gets a friendly "I didn't
  get that"; he never opens Google by himself.
- **Search**: "search ABC Trucking", "look up XYZ Logistics MC number", "google ABC Trucking", "एबीसी ट्रकिंग सर्च करो",
  or "search it" after a question. Normal Google results open in your browser, always in English (no Google account
  needed). Google opens only when you ask him to search.
- **Ask about any company**: "Who owns ABC Trucking?", "What's the MC number of XYZ Logistics?" With the free Tavily key
  saved he reads the answer out, with links to where it came from. Without it he says so, and "search it" opens Google.
- **Open a page**: "open the carrier list", "go to settings".
- **Numbers from Carrier Mailer**: "how many emails went out today?", "how's the send going?", "how many
  carriers in Savannah?"
- **Keep talking**: switch it on and he listens again after each answer, like a conversation. Say "stop" to end.

**Giving him jobs to do.** Chomu fills everything in; the page then does it with its own buttons and checks.

| Say | What happens |
|---|---|
| "send the rate request to carriers in Houston", "send rate request to Houston", "ह्यूस्टन को रेट रिक्वेस्ट भेजो" | Fills in the Send page (port, template), previews it, then shows the **Send to 312 carriers?** box. Missing shipment details: he asks for them one at a time ("Where does it deliver?") and listens for your answer, no "Chomu" needed. Say "skip" / "रहने दो" to fill in the rest yourself. |
| "delivery Atlanta Georgia 30336, 40 high cube, 42000 pounds" (with the command, or on its own) | Puts each detail in its box, tidied ("Atlanta, GA 30336", "40' HC", "42,000 lbs"). |
| "...with the last shipment" (added to the above) | Fills in the shipment details from your last send. |
| "prepare the hot load for carriers in Savannah" | The same, but stops at the preview. |
| "email all customers", "send the customer intro to the Importers customers" | The same for customer groups. |
| "follow up on the last send" | Sets up a follow-up of your most recent send. |
| "send it", "preview", "send me a test" | Works on what is on the Send page now. |
| "pause the send", "pause the customer send", "hold the carrier send", "stop the send for now", "सेंड रोको" | Pauses straight away, no box (nothing goes out while paused). Without "carriers" or "customers", every send that is going is paused. |
| "continue sending", "continue sending to customers", "resume the carrier send", "keep sending", "कस्टमर्स की सेंड जारी रखो" | Shows one **Continue sending to customers?** box with how many are still to email; only your click carries on. Also for a send cut off when Carrier Mailer was closed. |
| "stop the send", "stop the customer send", "stop sending to carriers" | Shows the **Stop for good** box (for a send cut off by a restart: **Leave it unsent**). |
| "add john@abc.com to the do-not-email list" | Shows a box to confirm. |
| "add carrier john@abc.com to Houston", "add customer jane@xyz.com to Importers" | Shows a box to confirm. Only to a port or group you already have, so a misheard name never makes a new one. |
| "check for bounces", "edit the rate request template" | Does it. |

**No email ever goes out on his word alone.** A send, continuing a send, stopping one, a test email and adding to the
do-not-email list each show a box on the screen, and only your click on it does it. Saying "yes" while the box is open
only reminds you to press it; saying "no" / "नहीं" closes it, like **Not yet**. Carrier Mailer itself refuses a
send that was not confirmed in that box. He does not delete anything.

**Setting it up (once, about 2 minutes):**

1. Go to `app.tavily.com` and sign up (free, no credit card: 1,000 searches a month).
2. Copy your API key from the dashboard (it starts with `tvly-`).
3. In Carrier Mailer: **Settings > Chomu**, paste it into **Tavily key**, click **Save**.
4. The first time you press the microphone, Edge asks whether Carrier Mailer may use it: choose **Allow**.

**The voice:** Chomu has a child's voice: Ana, one of Edge's free "Natural" voices, which sound like a real person.
You can choose another voice and press **Try** under **Settings > Chomu**. The voice is made by Edge itself, so
it costs nothing and needs no account. Edge has no Hindi child's voice, so for Hindi and Punjabi he makes the Hindi voice
higher and a little quicker (**Settings > Chomu > How he sounds in Hindi and Punjabi**: like a child, younger, or as it is).

**What leaves your computer:** small talk stays on this computer. A company question goes to Tavily (only if its free
key is saved); when you ask him to search, your browser opens Google with it in English, as if you had typed it there.
Nothing Chomu uses costs money. When you talk, your voice goes to
Microsoft's speech service (Edge's own) to be turned into words. Your lists, log and emails are never sent anywhere
by Chomu.

**How it is kept safe:**

- The Tavily key is saved outside the Carrier Mailer folder, so it is never copied with it or uploaded to GitHub.
  The page is only ever told whether it is saved and its last 4 letters, and a saved key is never shown again.
- Only this computer can use it: the same protection as the rest of the screen (a private code on every request,
  and only `localhost` addresses accepted).
- The key is sent only to `api.tavily.com`, and if it tries to redirect the request somewhere else, it is stopped,
  so the key cannot be passed on.
- At most 20 searches a minute, so a stuck microphone cannot use up the free searches, and at most 10 Google pages a
  minute. Only `https://www.google.com/search` pages are ever opened.
- Text from the web is cleaned before it is shown: hidden characters are removed, and only normal `http`/`https`
  links are kept. It is shown as plain text, never run as code.

Web answers come from websites and can be wrong or out of date: check anything important (MC numbers, insurance)
at the source, such as FMCSA.

## Carrier list files

The **Carrier list** page accepts:

- **A simple list** (Excel or CSV): a top row of column names, then one row per carrier, e.g.
  `Port | Service | Email | Name`. Only an email column is needed; names such as "E-mail address",
  "Carrier name" or "Location" are recognised. Several emails in one cell are fine. With no Port
  column you are asked which port the carriers belong to; with no Service column they are "General".
- **The original workbook**: one sheet per port, one column per service type.

Before anything is saved you see how many carriers and ports were found and which entries were not
valid email addresses. Every change keeps a backup in `backup\` (the last 20), and
**Undo last change** goes back one step. Old `.xls` files must be saved as `.xlsx` or CSV first.

## Templates: required and optional details

In a template, `{delivery}` is a shipment detail you must fill in before sending. Optional ones:

- `{notes|}`: may be left empty, and then that whole line (or table row) is left out of the email.
- `{pickup_date|ASAP}`: may be left empty, and then the email says "ASAP".
- `Hi {name|there},` gives "Hi there," when the carrier's name is not known.

Ready-made templates: `rate_request`, `follow_up`, `hot_load` (urgent coverage) and `carrier_intro`
(asking new carriers to work with you).

## Using Google Workspace / Gmail instead of Microsoft 365

In **Settings**, click **Google Workspace / Gmail**. Then, one time (about 10 minutes):

1. Go to <https://console.cloud.google.com>, sign in with the account that will send, and create a
   project called `Carrier Mailer`.
2. Search for **Gmail API**, open it and click **Enable**.
3. Open **Google Auth Platform** (older screens: **OAuth consent screen**), click **Get started**,
   app name `Carrier Mailer`. Audience: **Internal** for a company Google Workspace account,
   **External** for a plain Gmail account (then add your address under **Test users**).
4. **Clients** (or **Credentials**) > **Create client** > **Desktop app** > **Create**.
5. Paste the **Client ID** and **Client secret** into Settings, click **Save**, then **Sign in to Google**.
   Google may warn that the app is not verified: it is your own app, so click **Continue**, and
   allow **Send email on your behalf**.

Notes: Google allows about 2,000 emails a day on Workspace and 500 on a free Gmail account, so keep
the daily limit below that. An **External** app in testing signs you out after 7 days; sign in again.
The Google sign-in is kept in `%LOCALAPPDATA%\carrier-mailer\google_token.json`. `settings.ini`
has `provider = microsoft` or `provider = google` under `[account]`; the command line uses the same choice.

## One-time setup (Microsoft 365)

### 1. Register the app with Microsoft (about 5 minutes)

This gives the script permission to send mail **as you, from your mailbox**,
after you sign in. It never sees your password.

1. Go to <https://entra.microsoft.com> and sign in with your work account.
2. Search for **App registrations** in the top bar, then click **New registration**.
   - **Name:** `Carrier Mailer`
   - **Supported account types:** *Accounts in this organizational directory only (single tenant)*
   - **Redirect URI:** choose **Public client/native (mobile & desktop)** and type `http://localhost`
   - Click **Register**.
3. On the app's **Overview** page, copy **Application (client) ID** and
   **Directory (tenant) ID** into `settings.ini`.
4. Open **API permissions**, then **Add a permission**, **Microsoft Graph**,
   **Delegated permissions**. Tick **Mail.Send** and click **Add permissions**.
   (*User.Read* is already there; keep it.)
5. If you are an admin, click **Grant admin consent**. If you are not, and step 2
   below says *Need admin approval*, send this to your IT team:
   > Please grant admin consent for the app "Carrier Mailer" (client ID: …) for the
   > delegated Microsoft Graph permission Mail.Send, so I can send email from my own mailbox.

If **New registration** is greyed out, your IT team has turned off app
registration for users. Ask them to create the app with the settings above and
send you the two IDs.

### 2. Sign in

```
python send_emails.py login
```

Your browser opens Microsoft's sign-in page. After you sign in, the terminal
shows which mailbox you are signed in as. The sign-in is remembered, so you
only repeat this if it expires. To sign out, delete
`%LOCALAPPDATA%\carrier-mailer\token.json`.

### 3. Write your template

Easiest in the screen: **Templates & signature**. Emails go out formatted, in
Outlook's usual Calibri 11, and look the same in Outlook and Gmail.
(On disk a template is `templates\<name>.html`, first line `Subject: ...`;
plain `.txt` templates still work and are turned into formatted ones when you
save them in the screen.)

These fields are filled in for each carrier automatically:

| Field | Becomes |
|---|---|
| `{port}` | The port, e.g. `Savannah, GA` |
| `{service}` | The service type(s) the address is listed under, e.g. `Hazmat` |
| `{name}` | The contact's name when the spreadsheet had one (often blank) |
| `{email}` | Their email address |

Any other field, like `{delivery}`, `{equipment}`, `{commodity}` or `{weight}`,
is a **shipment detail**: it becomes a box on the Send emails page, which you fill
in for each shipment (on the command line: `--field "delivery=Gaffney, SC"`).
Sending is blocked until every box is filled in, and while the template still has
`[Your name]` or `[Company ...]` style placeholders.

**Signature:** set it up once under **My signature** (you can paste or insert a
logo picture). It is added under every email; untick *Add my signature* on the
Send emails page to leave it out (command line: `--no-signature`).

**Attachments:** files added to a template (for example a rate sheet) go with
every email from that template; files attached on the Send emails page go with that
send only. Files and pictures together can be up to 3 MB per email.

## Running it from VS Code (no typing)

1. Open VS Code from the Start menu, then **File > Open Folder** and pick `D:\test`.
   If VS Code asks whether you trust the folder, choose **Yes**.
2. Click the **Run and Debug** icon on the left (the play button with a bug), pick
   an option from the drop-down at the top, and press the green ▶ button:
   - **1. List ports**
   - **2. Sign in to Microsoft**
   - **3. Preview emails (dry run, sends nothing)**: asks for port, service and template
   - **4. Send ONE test email to myself**
   - **5. SEND FOR REAL to carriers**
   - **Rebuild email list from the Excel file**
3. Output appears in the **Terminal** panel at the bottom. You can also type any
   of the commands below there (**Terminal > New Terminal**).

## Everyday use

```
python send_emails.py ports                       # all ports with email counts
python send_emails.py ports Savannah              # services and counts for one port

# 1. Dry run: shows who would get it and a sample email. Sends nothing.
python send_emails.py send --port "Charleston, SC" --template rate_request --field "shipment_type=Import" --field "delivery=859 Victory Trail Road, Gaffney, SC 29340" --field "equipment=40 HQ" --field "commodity=Non Haz" --field "weight=55050 lbs"

# 2. Send one sample to yourself only: the same command plus
#    --test-to you@yourcompany.com

# 3. Send for real: the same command plus
#    --send
```

Useful options:

- `--port` and `--service` can be repeated. Leave out `--service` to email every service at the port.
- `--limit 20` sends to at most 20 addresses in this run.
- `--attach "C:\path\rate sheet.pdf"` attaches a file (3 MB total at most).
- `--campaign "Jan 2027 rates"` starts a fresh campaign. By default the campaign
  is *template + port + shipment details*, and anyone already emailed in that
  campaign is skipped (a different shipment is a new campaign automatically).
  That is why re-running after an interruption, or after the daily cap, just
  continues where it stopped.

## Asking Claude to send

Say something like *"Send rate_request to the Hazmat carriers in Savannah, GA."*
Claude runs the dry run, shows you how many people it will go to and a sample
email, and sends only after you say yes.

## Limits and good practice

- **Two sends at once:** one send to carriers (Task 1) and one to customers
  (Task 2) can run side by side, each with its own progress and Stop button; a
  follow-up runs as the task of the people it goes to. They share the daily cap
  and one mailbox: emails still go out one at a time, at least 2 seconds apart.
- **Pause, Continue, Stop:** *Pause* holds a send after the current email and
  *Continue sending* carries on from the same place. A paused send keeps its
  task busy and its remaining emails set aside from the daily cap. *Stop* ends
  the send; preview and send again later to carry on (anyone already emailed
  is skipped).
- **If Carrier Mailer closes in the middle of a send** (or a problem stops
  it), the send is kept in `unfinished_sends\`. Start Carrier Mailer again: the
  send shows as *Not finished* with **Continue sending** (the same email, files
  and settings, skipping everyone it already reached) and **Don't continue**.
- **High importance:** switch on **High importance** on the Send emails page and
  Outlook shows a red ! next to the email. It starts on for customers (and
  follow-ups to customers) and off for carriers; whatever you choose is
  remembered on this computer for next time, separately for carriers, customers
  and follow-ups.
- **Linked customer Excel file:** on the *Customer list* page, under *Link your
  customer Excel file*, choose the workbook on this PC (files in your OneDrive
  folder too) and tick its customer sheets. From then on, every time you press
  Save in Excel, those groups update by themselves within a few seconds, even
  while the file is open in Excel. Other groups are left alone. If a save would
  drop more than half of the linked customers at once, nothing changes until you
  press *Read it now*. *Unlink* stops following the file and keeps the customers.
- **Templates are never replaced by accident:** saving a template under the name
  of another one asks first.
- **BCC groups (carriers only):** under *How to send*, choose **Groups in BCC of
  20** (2 to 50). Each email goes to you with up to that many carriers hidden in
  BCC, so far fewer emails go out. Everyone in a group gets the same email, so
  fields like `{name}` come out blank: write `{name|there}` to show a word
  instead (the preview warns you). One email per carrier, greeted by name, gets
  more replies and is less likely to land in spam. The send log still has one
  line per carrier, and the test email goes only to you, with nobody in BCC.
- **Problems:** unexpected errors are written with their details to
  `errors.log` in the program folder; send it along when asking for help.
- **Daily cap:** `daily_cap` in `settings.ini` (default 300). Microsoft's hard
  limit is 10,000 recipients a day and 30 messages a minute, but a mailbox that
  suddenly emails hundreds of outside addresses can be blocked from sending.
  Start low and raise the cap slowly.
- **Hourly limits:** `hourly_cap_carriers` and `hourly_cap` (customers) in
  `settings.ini`, or *Carriers per hour* and *Customers per hour* on the Settings
  page (400 to start with; 0 = none). Everyone in a BCC email counts. The carriers'
  limit counts every email of the last hour, the customers' limit only those to
  customers. A change applies to sends started after it. The time between emails gets longer where needed, so a
  BCC email to 20 carriers is followed by a wait of 3 minutes instead of 8 seconds.
  Microsoft advises at most 400 to 500 outside people an hour and 1,000 a day.
- **Small print:** every email that does not say how to opt out yet gets "If you
  would rather not hear from us, reply STOP..." at the very end. Fill in your
  company's postal address under *Settings*, *Small print under every email*, and
  it is shown there too. The preview and the test email show exactly what goes out.
- **Spam check:** the preview lists what could push a send into spam folders (too
  many people today, people emailed in the last 3 days, High importance, BCC, the
  same text for everyone, a loud subject, attached files...). It never stops a
  send. *Leave them out* skips everyone emailed in the last 3 days.
- **Cleaner emails:** text copied from a web page brings hundreds of useless
  formatting codes along. They are left out of the email when it is sent; how it
  looks does not change, and your template files stay as they are until you save them.
- **When Microsoft blocks your mailbox** ("bad outbound sender"): sends stop with a
  message, and can be continued once your email admin has lifted the block
  (Microsoft Defender, *Restricted entities*). The addresses in those notices are
  not treated as bounced.
- **Big ports:** Nashville, Savannah, Charleston, Chicago and Los Angeles each
  have about 1,000 addresses or more. Split them over several days, or switch
  to a bulk email service (Amazon SES, Brevo) if you do this often.
- **Opt-outs:** keep the opt-out line switched on (Settings), and add anyone who
  replies "unsubscribe" to `unsubscribes.txt`. US (CAN-SPAM) and Canadian (CASL)
  rules apply to commercial email, and many of these ports are in Canada.
- **Failed and bounced emails (automatic):** after each send, and every 20 minutes
  while the screen is open, Carrier Mailer:
  - records every address Microsoft refused (for example *recipient isn't valid*)
    and every carrier whose email came back as undeliverable in `bad_emails.csv`;
  - takes those addresses off `carrier_emails.csv` and `emails_by_port.csv`, under
    every port, and leaves them out when an updated Excel file is uploaded;
  - skips them in every send, even while a carrier file is open in Excel.

  A "mailbox full" bounce may be temporary: it is kept the first time and removed
  when it happens again on another day. The **Bounced & do-not-email** page shows
  the list, with **Check now**, **Excel** (to download it), **Take off** and **Put back**.

  To find bounces it opens only the "Undeliverable" notices in your Inbox. Once a
  bounce is recorded in `bad_emails.csv`, its notice is moved from the Inbox to
  **Deleted Items** (still restorable in Outlook); notices that match no carrier
  are left alone. The first time, press **Allow reading bounce notices** and click
  **Accept** on the Microsoft page (this adds the *Mail.ReadWrite* permission,
  needed to move the notices; if it says *Need admin approval*, add
  **Mail.ReadWrite** under the app's **API permissions** in Entra, or ask IT).
  Failed sends are handled without it.
  Command line: `python send_emails.py login --read-mail` once, then
  `python send_emails.py bounces`. Lots of bounces can get a mailbox blocked from
  sending, which is why bad addresses are removed straight away.

## Updating the carrier list

After editing the spreadsheet, rebuild the CSV files:

```
python extract_emails.py "D:\Carrier List (updated).xlsx"
```

Addresses in `bad_emails.csv` that were taken off the list stay out.

## Customers and follow-ups

* **Customer templates**: `customer_intro` and `customer_follow_up`. Besides `{name}` and `{email}` they can use
  `{first_name|there}`, `{company|your organization}`, `{city}` and `{group}`. Any template can hold `{signature}`
  to put your signature at that spot (both customer templates have it above the small-print line); without it the
  signature goes at the very end. A company name is only kept when it
  matches the email's domain, and a contact name only when it clearly belongs to that address, so a wrong name is
  not put in front of a customer.
* **The law (CAN-SPAM)**: sales emails must show your business's postal address and a way to opt out. Both customer
  templates end with a line for this; replace `[your company mailing address]` before sending (sending is blocked
  until you do).
* **Replies and STOP** (Microsoft 365, after "Allow reading bounce notices"): the check that finds bounces also notes
  who replied (looking only at the sender and first line). A follow-up skips anyone who replied, or whose company
  replied from another address. Anyone who replies "STOP" or "unsubscribe" goes on the do-not-email list
  automatically. With Google, replies are not detected, so check the follow-up's address list before sending.
* Failed, bounced and do-not-email addresses stay in the customer list but are always skipped.
