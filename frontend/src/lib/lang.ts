// Chomu's language: English, Hindi or Punjabi. It sets what Edge's speech service listens for (one language at a time;
// Hindi and Punjabi also catch English words mixed in), the voice he speaks with, and the language of his replies.
// The server translates his own sentences (chomu_lang.py); the few the page says itself are translated here.
// No imports, so it can be checked on its own.

export type Lang = "en" | "hi" | "pa";
const LANG_KEY = "cm.assistant.lang";
export const LANGS: { id: Lang; name: string; hint: string }[] = [
  { id: "en", name: "English", hint: "Say \"Chomu\" and what you need" },
  { id: "hi", name: "हिंदी (Hindi)", hint: "\"चोमू\" बोलिए और अपना काम" },
  { id: "pa", name: "ਪੰਜਾਬੀ (Punjabi)", hint: "\"ਚੋਮੂ\" ਬੋਲੋ ਤੇ ਆਪਣਾ ਕੰਮ" },
];
export const isLang = (v: unknown): v is Lang => v === "en" || v === "hi" || v === "pa";
export function getLang(): Lang {
  try { const v = localStorage.getItem(LANG_KEY); return isLang(v) ? v : "en"; } catch { return "en"; }
}
/** Chomu's window and Settings both offer the choice: each hears when the other changes it */
export function setLang(l: Lang) {
  localStorage.setItem(LANG_KEY, l);
  window.dispatchEvent(new Event("cm-lang"));
}
export function onLangChange(fn: () => void) {
  window.addEventListener("cm-lang", fn);
  return () => window.removeEventListener("cm-lang", fn);
}

/** what Edge's speech service listens for */
export const LISTEN_AS: Record<Lang, string> = { en: "en-US", hi: "hi-IN", pa: "pa-IN" };

const DEVA = /[ऀ-ॿ]/;
const GURU = /[਀-੿]/;
export const hasIndic = (s: string) => DEVA.test(s) || GURU.test(s);
/** letters (or digits) in any of the three scripts: enough to be a question */
export const letterCount = (s: string) => s.replace(/[^a-z0-9ऀ-ॿ਀-੿]/gi, "").length;

/** Punjabi letters to Hindi ones: Edge has no Punjabi voice, and a Hindi voice reads Punjabi well in Hindi letters */
export function gurmukhiToDevanagari(text: string) {
  const full: Record<string, string> = { "ੲਿ": "इ", "ੲੀ": "ई", "ੲੇ": "ए", "ੳੁ": "उ",
    "ੳੂ": "ऊ", "ੳੋ": "ओ" };
  let out = "";
  for (let i = 0; i < text.length; i++) {
    const c = text[i], o = c.charCodeAt(0);
    if (o < 0x0a00 || o > 0x0a7f) out += c;
    else if (c === "ੱ") { // addak: doubles the next consonant
      const n = text.charCodeAt(i + 1);
      if (n >= 0x0a15 && n <= 0x0a39) out += String.fromCharCode(n - 0x100) + "्";
    } else if (c === "ੰ") out += "ं"; // tippi
    else if (c === "ੲ" || c === "ੳ") {
      const f = full[c + (text[i + 1] || "")];
      if (f) { out += f; i++; } else out += c === "ੲ" ? "अ" : "उ";
    } else if (c === "ਲ਼") out += "ल";
    else out += String.fromCharCode(o - 0x100);
  }
  return out;
}

/** "Yes?" when you just say his name */
export const YES: Record<Lang, string[]> = {
  en: ["Yes?", "I'm here!", "Yes, what can I do?", "Hi! What do you need?"],
  hi: ["हाँ जी?", "जी, बताइए?", "मैं यहाँ हूँ! बताइए?", "हाँ, क्या करना है?"],
  pa: ["ਹਾਂ ਜੀ?", "ਜੀ, ਦੱਸੋ?", "ਮੈਂ ਇੱਥੇ ਹਾਂ! ਦੱਸੋ?", "ਹਾਂ, ਕੀ ਕਰਨਾ ਹੈ?"],
};

const LANE: Record<"hi" | "pa", Record<string, string>> = {
  hi: { carriers: "कैरियर्स", customers: "कस्टमर्स", "carriers and customers": "कैरियर्स और कस्टमर्स" },
  pa: { carriers: "ਕੈਰੀਅਰਾਂ", customers: "ਕਸਟਮਰਾਂ", "carriers and customers": "ਕੈਰੀਅਰਾਂ ਤੇ ਕਸਟਮਰਾਂ" },
};
const lane = (l: "hi" | "pa", x: string) => LANE[l][x] || x;
const who = (l: "hi" | "pa", n: string) => n.replace(/\b(carriers?|customers?|people|person)\b/,
  (w) => (l === "hi" ? { carrier: "कैरियर", carriers: "कैरियर्स", customer: "कस्टमर", customers: "कस्टमर्स", person: "व्यक्ति", people: "लोग" }
    : { carrier: "ਕੈਰੀਅਰ", carriers: "ਕੈਰੀਅਰਾਂ", customer: "ਕਸਟਮਰ", customers: "ਕਸਟਮਰਾਂ", person: "ਬੰਦਾ", people: "ਲੋਕ" })[w] || w);

type Line = [RegExp, (m: RegExpMatchArray) => string, (m: RegExpMatchArray) => string];
// the sentences the page says itself (Hindi, Punjabi); anything else stays as it is
const LINES: Line[] = [
  [/^Nothing is sending right now\.$/, () => "अभी कुछ नहीं भेजा जा रहा।", () => "ਹੁਣ ਕੁਝ ਨਹੀਂ ਭੇਜਿਆ ਜਾ ਰਿਹਾ।"],
  [/^The send to (\w+) is not (?:sending right now|running)\.$/, (m) => `${lane("hi", m[1])} की सेंड अभी नहीं चल रही।`,
    (m) => `${lane("pa", m[1])} ਦੀ ਸੈਂਡ ਹੁਣ ਨਹੀਂ ਚੱਲ ਰਹੀ।`],
  [/^Paused the send to (.+?)\. Nothing more goes out.*$/s,
    (m) => `${lane("hi", m[1])} की सेंड रोक दी। जब तक आप "सेंड जारी रखो" न बोलें या Continue sending न दबाएँ, आगे कुछ नहीं जाएगा।`,
    (m) => `${lane("pa", m[1])} ਦੀ ਸੈਂਡ ਰੋਕ ਦਿੱਤੀ। ਜਦੋਂ ਤੱਕ ਤੁਸੀਂ "ਸੈਂਡ ਜਾਰੀ ਰੱਖੋ" ਨਾ ਬੋਲੋ ਜਾਂ Continue sending ਨਾ ਦਬਾਓ, ਅੱਗੇ ਕੁਝ ਨਹੀਂ ਜਾਵੇਗਾ।`],
  [/^There is nothing to continue for (\w+)\.$/, (m) => `${lane("hi", m[1])} के लिए जारी रखने को कुछ नहीं है।`,
    (m) => `${lane("pa", m[1])} ਲਈ ਜਾਰੀ ਰੱਖਣ ਨੂੰ ਕੁਝ ਨਹੀਂ ਹੈ।`],
  [/^There is no paused or unfinished send to continue\.$/, () => "जारी रखने के लिए कोई रुकी हुई या अधूरी सेंड नहीं है।",
    () => "ਜਾਰੀ ਰੱਖਣ ਲਈ ਕੋਈ ਰੁਕੀ ਹੋਈ ਜਾਂ ਅਧੂਰੀ ਸੈਂਡ ਨਹੀਂ ਹੈ।"],
  [/^Which send should I continue.*$/, () => "कौन सी सेंड जारी रखूँ: कैरियर्स या कस्टमर्स?", () => "ਕਿਹੜੀ ਸੈਂਡ ਜਾਰੀ ਰੱਖਾਂ: ਕੈਰੀਅਰਾਂ ਜਾਂ ਕਸਟਮਰਾਂ?"],
  [/^Which send should I stop.*$/s, () => "कौन सी सेंड बंद करूँ: कैरियर्स या कस्टमर्स? या दोनों को रोकने के लिए \"रोक दो\" बोलिए।",
    () => "ਕਿਹੜੀ ਸੈਂਡ ਬੰਦ ਕਰਾਂ: ਕੈਰੀਅਰਾਂ ਜਾਂ ਕਸਟਮਰਾਂ? ਜਾਂ ਦੋਵਾਂ ਨੂੰ ਰੋਕਣ ਲਈ \"ਰੋਕ ਦਿਓ\" ਬੋਲੋ।"],
  [/^Press "([^"]+)" on the screen to carry on\.$/, (m) => `जारी रखने के लिए स्क्रीन पर "${m[1]}" दबाइए।`,
    (m) => `ਜਾਰੀ ਰੱਖਣ ਲਈ ਸਕ੍ਰੀਨ 'ਤੇ "${m[1]}" ਦਬਾਓ।`],
  [/^The send to (.+?) is already on hold\..*$/s,
    (m) => `${m[1].split(" and ").map((w) => lane("hi", w)).join(" और ")} की सेंड पहले से रुकी है। जब तक आप "सेंड जारी रखो" बोलकर बटन न दबाएँ, कुछ नहीं जाएगा।`,
    (m) => `${m[1].split(" and ").map((w) => lane("pa", w)).join(" ਤੇ ")} ਦੀ ਸੈਂਡ ਪਹਿਲਾਂ ਹੀ ਰੁਕੀ ਹੈ। ਜਦੋਂ ਤੱਕ ਤੁਸੀਂ "ਸੈਂਡ ਜਾਰੀ ਰੱਖੋ" ਬੋਲ ਕੇ ਬਟਨ ਨਾ ਦਬਾਓ, ਕੁਝ ਨਹੀਂ ਜਾਵੇਗਾ।`],
  [/^Press "Leave it unsent" on the screen.*$/, () => "बंद करने के लिए स्क्रीन पर \"Leave it unsent\" दबाइए, या \"Keep it\"।",
    () => "ਬੰਦ ਕਰਨ ਲਈ ਸਕ੍ਰੀਨ 'ਤੇ \"Leave it unsent\" ਦਬਾਓ, ਜਾਂ \"Keep it\"।"],
  [/^Okay, it stays on hold\..*$/s, () => "ठीक है, यह रुकी रहेगी। आगे भेजना हो तो \"सेंड जारी रखो\" बोलिए।",
    () => "ਠੀਕ ਹੈ, ਇਹ ਰੁਕੀ ਰਹੇਗੀ। ਅੱਗੇ ਭੇਜਣਾ ਹੋਵੇ ਤਾਂ \"ਸੈਂਡ ਜਾਰੀ ਰੱਖੋ\" ਬੋਲੋ।"],
  [/^The send to (\w+) is stopped for good\.$/, (m) => `${lane("hi", m[1])} की सेंड हमेशा के लिए बंद कर दी।`,
    (m) => `${lane("pa", m[1])} ਦੀ ਸੈਂਡ ਹਮੇਸ਼ਾ ਲਈ ਬੰਦ ਕਰ ਦਿੱਤੀ।`],
  [/^Okay, it stays paused\.$/, () => "ठीक है, यह रुकी रहेगी।", () => "ਠੀਕ ਹੈ, ਇਹ ਰੁਕੀ ਰਹੇਗੀ।"],
  [/^Sending to (\w+) again\.$/, (m) => `${lane("hi", m[1])} को फिर से भेज रहा हूँ।`, (m) => `${lane("pa", m[1])} ਨੂੰ ਫਿਰ ਤੋਂ ਭੇਜ ਰਿਹਾ ਹਾਂ।`],
  [/^Press "Stop for good" on the screen.*$/, () => "बंद करने के लिए स्क्रीन पर \"Stop for good\" दबाइए, या \"Keep it\"।",
    () => "ਬੰਦ ਕਰਨ ਲਈ ਸਕ੍ਰੀਨ 'ਤੇ \"Stop for good\" ਦਬਾਓ, ਜਾਂ \"Keep it\"।"],
  [/^Okay, it keeps going\.$/, () => "ठीक है, यह चलती रहेगी।", () => "ਠੀਕ ਹੈ, ਇਹ ਚੱਲਦੀ ਰਹੇਗੀ।"],
  [/^Stopping the send to (\w+) after the current email\.$/, (m) => `इस ईमेल के बाद ${lane("hi", m[1])} की सेंड बंद हो जाएगी।`,
    (m) => `ਇਸ ਈਮੇਲ ਤੋਂ ਬਾਅਦ ${lane("pa", m[1])} ਦੀ ਸੈਂਡ ਬੰਦ ਹੋ ਜਾਵੇਗੀ।`],
  [/^Press "Add it" on the screen to add (\S+) to (.+)\.$/, (m) => `${m[1]} को ${m[2]} में जोड़ने के लिए स्क्रीन पर "Add it" दबाइए।`,
    (m) => `${m[1]} ਨੂੰ ${m[2]} ਵਿੱਚ ਜੋੜਨ ਲਈ ਸਕ੍ਰੀਨ 'ਤੇ "Add it" ਦਬਾਓ।`],
  [/^Press "Add it" on the screen to add (\S+)\.$/, (m) => `${m[1]} को जोड़ने के लिए स्क्रीन पर "Add it" दबाइए।`,
    (m) => `${m[1]} ਨੂੰ ਜੋੜਨ ਲਈ ਸਕ੍ਰੀਨ 'ਤੇ "Add it" ਦਬਾਓ।`],
  [/^Okay, I didn't add it\.$/, () => "ठीक है, मैंने नहीं जोड़ा।", () => "ਠੀਕ ਹੈ, ਮੈਂ ਨਹੀਂ ਜੋੜਿਆ।"],
  [/^Added (\S+) to the do-not-email list\.$/, (m) => `${m[1]} को डू-नॉट-ईमेल लिस्ट में जोड़ दिया।`,
    (m) => `${m[1]} ਨੂੰ ਡੂ-ਨਾਟ-ਈਮੇਲ ਲਿਸਟ ਵਿੱਚ ਜੋੜ ਦਿੱਤਾ।`],
  [/^(\S+) was already on the do-not-email list\.$/, (m) => `${m[1]} पहले से डू-नॉट-ईमेल लिस्ट में है।`,
    (m) => `${m[1]} ਪਹਿਲਾਂ ਹੀ ਡੂ-ਨਾਟ-ਈਮੇਲ ਲਿਸਟ ਵਿੱਚ ਹੈ।`],
  [/^Done\. ([\d,]+) bounced address(?:es are| is) on the list\.$/, (m) => `हो गया। लिस्ट में ${m[1]} बाउंस हुए पते हैं।`,
    (m) => `ਹੋ ਗਿਆ। ਲਿਸਟ ਵਿੱਚ ${m[1]} ਬਾਊਂਸ ਹੋਏ ਪਤੇ ਹਨ।`],
  [/^I can't send this yet\. (.*)$/s, (m) => `मैं अभी यह नहीं भेज सकता। ${m[1]}`, (m) => `ਮੈਂ ਹਾਲੇ ਇਹ ਨਹੀਂ ਭੇਜ ਸਕਦਾ। ${m[1]}`],
  [/^Sign in to (.+?) first, in Settings\. Then I can send you a test\.$/, (m) => `पहले Settings में ${m[1]} में साइन इन कीजिए। फिर मैं आपको टेस्ट भेज सकता हूँ।`,
    (m) => `ਪਹਿਲਾਂ Settings ਵਿੱਚ ${m[1]} ਵਿੱਚ ਸਾਈਨ ਇਨ ਕਰੋ। ਫਿਰ ਮੈਂ ਤੁਹਾਨੂੰ ਟੈਸਟ ਭੇਜ ਸਕਦਾ ਹਾਂ।`],
  [/^Fill in the shipment details first, then ask for the test again\.$/, () => "पहले शिपमेंट की डिटेल्स भरिए, फिर टेस्ट दोबारा माँगिए।",
    () => "ਪਹਿਲਾਂ ਸ਼ਿਪਮੈਂਟ ਦੀਆਂ ਡਿਟੇਲਾਂ ਭਰੋ, ਫਿਰ ਟੈਸਟ ਦੁਬਾਰਾ ਮੰਗੋ।"],
  [/^Type the address for the test under.*$/, () => "\"Send a test first\" के नीचे टेस्ट का पता लिखिए, फिर दोबारा कहिए।",
    () => "\"Send a test first\" ਹੇਠਾਂ ਟੈਸਟ ਦਾ ਪਤਾ ਲਿਖੋ, ਫਿਰ ਦੁਬਾਰਾ ਕਹੋ।"],
  [/^A test goes to (\S+)\. Press "Send the test" on the screen\.$/, (m) => `टेस्ट ${m[1]} पर जाएगा। स्क्रीन पर "Send the test" दबाइए।`,
    (m) => `ਟੈਸਟ ${m[1]} 'ਤੇ ਜਾਵੇਗਾ। ਸਕ੍ਰੀਨ 'ਤੇ "Send the test" ਦਬਾਓ।`],
  [/^Okay, no test was sent\.$/, () => "ठीक है, कोई टेस्ट नहीं भेजा।", () => "ਠੀਕ ਹੈ, ਕੋਈ ਟੈਸਟ ਨਹੀਂ ਭੇਜਿਆ।"],
  [/^I sent the test to (\S+)\. Check your inbox\.$/, (m) => `मैंने टेस्ट ${m[1]} पर भेज दिया। अपना इनबॉक्स देखिए।`,
    (m) => `ਮੈਂ ਟੈਸਟ ${m[1]} 'ਤੇ ਭੇਜ ਦਿੱਤਾ। ਆਪਣਾ ਇਨਬਾਕਸ ਦੇਖੋ।`],
  [/^It goes to ([\d,]+ \w+)(?:, in ([\d,]+) BCC emails?)?\. To start, press "(Send [\d,]+ now)" on the screen\. Or press "Not yet"\.$/,
    (m) => `यह ${who("hi", m[1])} को जाएगा${m[2] ? `, ${m[2]} BCC ईमेल में` : ""}। शुरू करने के लिए स्क्रीन पर "${m[3]}" दबाइए। या "Not yet" दबाइए।`,
    (m) => `ਇਹ ${who("pa", m[1])} ਨੂੰ ਜਾਵੇਗਾ${m[2] ? `, ${m[2]} BCC ਈਮੇਲਾਂ ਵਿੱਚ` : ""}। ਸ਼ੁਰੂ ਕਰਨ ਲਈ ਸਕ੍ਰੀਨ 'ਤੇ "${m[3]}" ਦਬਾਓ। ਜਾਂ "Not yet" ਦਬਾਓ।`],
  [/^Okay, nothing was sent\.$/, () => "ठीक है, कुछ नहीं भेजा गया।", () => "ਠੀਕ ਹੈ, ਕੁਝ ਨਹੀਂ ਭੇਜਿਆ ਗਿਆ।"],
  [/^Sending to ([\d,]+ \w+) now\..*$/, (m) => `अब ${who("hi", m[1])} को भेज रहा हूँ। कभी भी "चोमू, सेंड रोक दो" बोलिए।`,
    (m) => `ਹੁਣ ${who("pa", m[1])} ਨੂੰ ਭੇਜ ਰਿਹਾ ਹਾਂ। ਕਦੇ ਵੀ "ਚੋਮੂ, ਸੈਂਡ ਰੋਕ ਦਿਓ" ਬੋਲੋ।`],
  [/^([\d,]+ \w+) would get it\.(?: Before sending: (.*?))? Nothing is sent yet\.(?: Say "Chomu, send it".*)?$/s,
    (m) => `यह ${who("hi", m[1])} को जाएगा।${m[2] ? ` भेजने से पहले: ${m[2]}` : ""} अभी कुछ नहीं भेजा गया।${/Say/.test(m[0]) ? " तैयार हों तो \"चोमू, भेज दो\" बोलिए या Send दबाइए।" : ""}`,
    (m) => `ਇਹ ${who("pa", m[1])} ਨੂੰ ਜਾਵੇਗਾ।${m[2] ? ` ਭੇਜਣ ਤੋਂ ਪਹਿਲਾਂ: ${m[2]}` : ""} ਹਾਲੇ ਕੁਝ ਨਹੀਂ ਭੇਜਿਆ ਗਿਆ।${/Say/.test(m[0]) ? " ਤਿਆਰ ਹੋਵੋ ਤਾਂ \"ਚੋਮੂ, ਭੇਜ ਦਿਓ\" ਬੋਲੋ ਜਾਂ Send ਦਬਾਓ।" : ""}`],
  [/^Nobody would get it right now\.(?: Before sending: (.*?))? Nothing is sent yet\.$/s,
    (m) => `अभी यह किसी को नहीं जाएगा।${m[1] ? ` भेजने से पहले: ${m[1]}` : ""} अभी कुछ नहीं भेजा गया।`,
    (m) => `ਹਾਲੇ ਇਹ ਕਿਸੇ ਨੂੰ ਨਹੀਂ ਜਾਵੇਗਾ।${m[1] ? ` ਭੇਜਣ ਤੋਂ ਪਹਿਲਾਂ: ${m[1]}` : ""} ਹਾਲੇ ਕੁਝ ਨਹੀਂ ਭੇਜਿਆ ਗਿਆ।`],
  [/^Fill in the shipment details first: (.+?)\. Then say.*$/s,
    (m) => `पहले शिपमेंट की डिटेल्स भरिए: ${m[1]}। फिर "चोमू, भेज दो" बोलिए या Preview दबाइए। या अपने काम के साथ "पिछली शिपमेंट वाली" बोलिए।`,
    (m) => `ਪਹਿਲਾਂ ਸ਼ਿਪਮੈਂਟ ਦੀਆਂ ਡਿਟੇਲਾਂ ਭਰੋ: ${m[1]}। ਫਿਰ "ਚੋਮੂ, ਭੇਜ ਦਿਓ" ਬੋਲੋ ਜਾਂ Preview ਦਬਾਓ।`],
  [/^I couldn't finish setting that up\..*$/, () => "मैं यह पूरा तैयार नहीं कर पाया। Send emails पेज देखिए।",
    () => "ਮੈਂ ਇਹ ਪੂਰਾ ਤਿਆਰ ਨਹੀਂ ਕਰ ਸਕਿਆ। Send emails ਪੇਜ ਦੇਖੋ।"],
  [/^(.*) Tell me who should get it, like "send the rate request to carriers in Houston"\.$/s,
    (m) => `${m[1]} बताइए किसे भेजना है, जैसे "ह्यूस्टन के कैरियर्स को रेट रिक्वेस्ट भेजो"।`,
    (m) => `${m[1]} ਦੱਸੋ ਕਿਸ ਨੂੰ ਭੇਜਣਾ ਹੈ, ਜਿਵੇਂ "ਹਿਊਸਟਨ ਦੇ ਕੈਰੀਅਰਾਂ ਨੂੰ ਰੇਟ ਰਿਕਵੈਸਟ ਭੇਜੋ"।`],
  [/^I didn't catch that\..*$/, () => "मैं सुन नहीं पाया। माइक्रोफ़ोन दबाकर थोड़ा पास से बोलिए, या लिख दीजिए।",
    () => "ਮੈਂ ਸੁਣ ਨਹੀਂ ਸਕਿਆ। ਮਾਈਕ੍ਰੋਫ਼ੋਨ ਦਬਾ ਕੇ ਥੋੜ੍ਹਾ ਨੇੜਿਓਂ ਬੋਲੋ, ਜਾਂ ਲਿਖ ਦਿਓ।"],
];

/** one of the page's own sentences in Chomu's language (already-translated text and web answers stay as they are) */
export function tr(text: string, lang: Lang = getLang()) {
  if (lang === "en" || !text || hasIndic(text)) return text;
  for (const [re, hi, pa] of LINES) {
    const m = text.trim().match(re);
    if (m) return lang === "hi" ? hi(m) : pa(m);
  }
  return text;
}

// Chomu's questions for the shipment details still empty on the Send page, one at a time
const ASK: Record<string, Record<Lang, string>> = {
  shipment_type: { en: "Is it import, export, or something else?", hi: "यह इम्पोर्ट है, एक्सपोर्ट, या कुछ और?",
    pa: "ਇਹ ਇੰਪੋਰਟ ਹੈ, ਐਕਸਪੋਰਟ, ਜਾਂ ਕੁਝ ਹੋਰ?" },
  delivery: { en: "Where does it deliver? Say the city, state and ZIP.", hi: "डिलीवरी कहाँ है? शहर, स्टेट और ज़िप बताइए।",
    pa: "ਡਿਲੀਵਰੀ ਕਿੱਥੇ ਹੈ? ਸ਼ਹਿਰ, ਸਟੇਟ ਤੇ ਜ਼ਿਪ ਦੱਸੋ।" },
  equipment: { en: "What equipment? For example, 40 high cube.", hi: "कौन सा इक्विपमेंट? जैसे, 40 हाई क्यूब।",
    pa: "ਕਿਹੜਾ ਇਕੁਇਪਮੈਂਟ? ਜਿਵੇਂ, 40 ਹਾਈ ਕਿਊਬ।" },
  commodity: { en: "What's the commodity?", hi: "माल क्या है? कमोडिटी बताइए।", pa: "ਮਾਲ ਕੀ ਹੈ? ਕਮੋਡਿਟੀ ਦੱਸੋ।" },
  weight: { en: "How much does it weigh?", hi: "वज़न कितना है?", pa: "ਵਜ਼ਨ ਕਿੰਨਾ ਹੈ?" },
  containers: { en: "How many containers?", hi: "कितने कंटेनर हैं?", pa: "ਕਿੰਨੇ ਕੰਟੇਨਰ ਹਨ?" },
  ready_date: { en: "When is it ready?", hi: "यह कब तैयार होगा?", pa: "ਇਹ ਕਦੋਂ ਤਿਆਰ ਹੋਵੇਗਾ?" },
  pickup_date: { en: "When is the pickup?", hi: "पिकअप कब है?", pa: "ਪਿਕਅੱਪ ਕਦੋਂ ਹੈ?" },
  reply_by: { en: "By when should they reply?", hi: "जवाब कब तक चाहिए?", pa: "ਜਵਾਬ ਕਦੋਂ ਤੱਕ ਚਾਹੀਦਾ ਹੈ?" },
  notes: { en: "Any notes for them?", hi: "कोई नोट लिखना है?", pa: "ਕੋਈ ਨੋਟ ਲਿਖਣਾ ਹੈ?" },
};
const FIRST: Record<Lang, string> = { en: "I need a few shipment details.", hi: "मुझे शिपमेंट की कुछ डिटेल्स चाहिए।",
  pa: "ਮੈਨੂੰ ਸ਼ਿਪਮੈਂਟ ਦੀਆਂ ਕੁਝ ਡਿਟੇਲਾਂ ਚਾਹੀਦੀਆਂ ਹਨ।" };
const GOT: Record<Lang, string> = { en: "Got it.", hi: "ठीक है।", pa: "ਠੀਕ ਹੈ।" };

/** "Where does it deliver?": first, the start of the questions; else, after an answer */
export function fieldQuestion(name: string, label: string, first: boolean, lang: Lang = getLang()) {
  const q = ASK[name]?.[lang] || (lang === "hi" ? `${label} क्या है?` : lang === "pa" ? `${label} ਕੀ ਹੈ?` : `What's the ${label.toLowerCase()}?`);
  return `${first ? FIRST[lang] : GOT[lang]} ${q}`;
}

/** what Chomu says after filling in shipment details */
export const FILLED: Record<"done" | "ready" | "noForm" | "noLast", Record<Lang, string>> = {
  done: { en: "Got it, everything's filled in.", hi: "ठीक है, सब भर दिया।", pa: "ਠੀਕ ਹੈ, ਸਭ ਭਰ ਦਿੱਤਾ।" },
  ready: { en: "Filled in. Say \"Chomu, send it\" when you're ready.", hi: "भर दिया। तैयार हों तो \"चोमू, भेज दो\" बोलिए।",
    pa: "ਭਰ ਦਿੱਤਾ। ਤਿਆਰ ਹੋਵੋ ਤਾਂ \"ਚੋਮੂ, ਭੇਜ ਦਿਓ\" ਬੋਲੋ।" },
  noForm: { en: "Noted. Now tell me who it's for, like \"send the rate request to Houston\".",
    hi: "नोट कर लिया। अब बताइए किसे भेजना है, जैसे \"ह्यूस्टन को रेट रिक्वेस्ट भेजो\"।",
    pa: "ਨੋਟ ਕਰ ਲਿਆ। ਹੁਣ ਦੱਸੋ ਕਿਸ ਨੂੰ ਭੇਜਣਾ ਹੈ, ਜਿਵੇਂ \"ਹਿਊਸਟਨ ਨੂੰ ਰੇਟ ਰਿਕਵੈਸਟ ਭੇਜੋ\"।" },
  noLast: { en: "There are no saved shipment details yet.", hi: "अभी कोई पिछली शिपमेंट डिटेल्स सेव नहीं हैं।",
    pa: "ਹਾਲੇ ਕੋਈ ਪਿਛਲੀ ਸ਼ਿਪਮੈਂਟ ਡਿਟੇਲਾਂ ਸੇਵ ਨਹੀਂ ਹਨ।" },
};

// "yes" or "no" said while a confirmation box is on the screen: no closes it (like "Not yet"); yes only gets a reminder
// to press the button, because a send, continue, stop, test or list change always waits for your click
export const SAID_YES = /^(?:(?:chomu|चोमू|ਚੋਮੂ)[\s,]*)?(?:yes|yeah|yep|yup|sure|ok(?:ay)?|go(?: ahead)?|do it|confirm|send(?: it| them)?(?: now)?|हां|हाँ|हा|जी|हांजी|ठीक है|भेज दो|भेजो|ਹਾਂ|ਜੀ|ਠੀਕ ਹੈ|ਭੇਜ ਦਿਓ|ਭੇਜੋ)(?:\s+(?:please|now|जी|ਜੀ|दो|ਦਿਓ))*[\s.!।]*$/i;
export const SAID_NO = /^(?:(?:chomu|चोमू|ਚੋਮੂ)[\s,]*)?(?:no|nope|nah|not yet|not now|cancel|don'?t|do not|wait|stop|नहीं|नही|ना|मत|रुको|रुकिए|अभी नहीं|रहने दो|ਨਹੀਂ|ਨਾ|ਰੁਕੋ|ਹਾਲੇ ਨਹੀਂ|ਰਹਿਣ ਦਿਓ)(?:\s+(?:send|sending|it|please|भेजो|ਭੇਜੋ))*[\s.!।]*$/i;
export function pressIt(yes: string, no: string, lang: Lang = getLang()) {
  return lang === "hi" ? `मैं यह बटन खुद नहीं दबा सकता। भेजने के लिए स्क्रीन पर "${yes}" दबाइए, या "${no}"।`
    : lang === "pa" ? `ਮੈਂ ਇਹ ਬਟਨ ਆਪ ਨਹੀਂ ਦਬਾ ਸਕਦਾ। ਅੱਗੇ ਵਧਣ ਲਈ ਸਕ੍ਰੀਨ 'ਤੇ "${yes}" ਦਬਾਓ, ਜਾਂ "${no}"।`
      : `I can't press that one for you: press "${yes}" on the screen to go ahead, or "${no}".`;
}

/** his first message in the chat window */
export const HELLO_IN: Record<"hi" | "pa", string> = {
  hi: "नमस्ते! मैं चोमू हूँ। किसी भी कंपनी के बारे में पूछिए, जैसे \"ABC Trucking का मालिक कौन है?\", या \"गूगल पर ABC Trucking\" बोलिए। " +
    "मैं काम भी कर सकता हूँ, जैसे \"ह्यूस्टन के कैरियर्स को रेट रिक्वेस्ट भेजो\" या \"सेंड रोक दो\": कोई भी ईमेल जाने से पहले आप स्क्रीन पर " +
    "बटन दबाते हैं। और जानने के लिए \"मदद\" बोलिए।",
  pa: "ਸਤ ਸ੍ਰੀ ਅਕਾਲ! ਮੈਂ ਚੋਮੂ ਹਾਂ। ਕਿਸੇ ਵੀ ਕੰਪਨੀ ਬਾਰੇ ਪੁੱਛੋ, ਜਿਵੇਂ \"ABC Trucking ਦਾ ਮਾਲਕ ਕੌਣ ਹੈ?\", ਜਾਂ \"ਗੂਗਲ 'ਤੇ ABC Trucking\" ਬੋਲੋ। " +
    "ਮੈਂ ਕੰਮ ਵੀ ਕਰ ਸਕਦਾ ਹਾਂ, ਜਿਵੇਂ \"ਹਿਊਸਟਨ ਦੇ ਕੈਰੀਅਰਾਂ ਨੂੰ ਰੇਟ ਰਿਕਵੈਸਟ ਭੇਜੋ\" ਜਾਂ \"ਸੈਂਡ ਰੋਕ ਦਿਓ\": ਕੋਈ ਵੀ ਈਮੇਲ ਜਾਣ ਤੋਂ ਪਹਿਲਾਂ ਤੁਸੀਂ " +
    "ਸਕ੍ਰੀਨ 'ਤੇ ਬਟਨ ਦਬਾਉਂਦੇ ਹੋ। ਹੋਰ ਜਾਣਨ ਲਈ \"ਮਦਦ\" ਬੋਲੋ।",
};
