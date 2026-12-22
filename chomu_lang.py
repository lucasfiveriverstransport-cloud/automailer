"""Chomu in Hindi and Punjabi.

Understanding: what you say in Hindi or Punjabi (in Devanagari, Gurmukhi or Roman letters, mixed with English as
people speak) is turned into the English command Chomu already understands, so every command keeps the same checks
and the same on-screen confirmation. Port, group and template names said in Hindi or Punjabi letters ("ह्यूस्टन") are
matched to the names in your lists by how they sound, and only when one name clearly fits. Anything that is not a
command is looked up as a question, in the words you used.

Replying: Chomu's own sentences are translated here (translate_reply). Answers found on the web stay in the language
the web gave them. Punjabi is written in Gurmukhi; Edge has no Punjabi voice, so the page reads it with a Hindi voice.

Standard library only, and nothing here sends, pauses or changes anything.
"""
import difflib
import re
import unicodedata

LANGS = ("en", "hi", "pa")
DEVA = "ऀ-ॿ"
GURU = "਀-੿"
INDIC_RE = re.compile(f"[{DEVA}{GURU}]")
GURU_RE = re.compile(f"[{GURU}]")


def has_indic(text):
    return bool(INDIC_RE.search(text or ""))


def reply_language(text, lang):
    """The language to answer in: the one you chose, or the one you used if you wrote Hindi or Punjabi letters."""
    if GURU_RE.search(text or ""):
        return "pa"
    if has_indic(text):
        return lang if lang in ("hi", "pa") else "hi"
    return lang if lang in LANGS else "en"


# ------------------------------------------------------------------ letters
def gurmukhi_to_devanagari(text):
    """Punjabi letters to Hindi ones (the two line up almost letter for letter), so one set of words below covers
    both, and a Hindi voice can read Punjabi out loud."""
    out, chars, i = [], list(text or ""), 0
    while i < len(chars):
        c = chars[i]
        o = ord(c)
        if not 0x0A00 <= o <= 0x0A7F:
            out.append(c)
        elif c == "ੱ":  # addak: doubles the next consonant
            if i + 1 < len(chars) and 0x0A15 <= ord(chars[i + 1]) <= 0x0A39:
                out.append(chr(ord(chars[i + 1]) - 0x100) + "्")
        elif c == "ੰ":  # tippi
            out.append("ं")
        elif c in "ੲੳ":  # vowel bearers: with the vowel sign after them, a full vowel
            nxt = chars[i + 1] if i + 1 < len(chars) else ""
            full = {"ੲਿ": "इ", "ੲੀ": "ई", "ੲੇ": "ए", "ੳੁ": "उ",
                    "ੳੂ": "ऊ", "ੳੋ": "ओ"}.get(c + nxt)
            if full:
                out.append(full)
                i += 1
            else:
                out.append("अ" if c == "ੲ" else "उ")
        elif c == "ਲ਼":  # ਲ਼
            out.append("ल")
        else:
            out.append(chr(o - 0x100))
        i += 1
    return "".join(out)


_PAIRS = re.compile("([कगचजटडतदपब])(?=[खघछझठढथधफभ])")  # क्ख, ग्घ...: the second letter is enough
_SAME = re.compile(f"([{DEVA}])\\1")


def _letters(text):
    """Hindi letters, one way of writing each sound (halant kept, for reading the word out)."""
    s = unicodedata.normalize("NFC", gurmukhi_to_devanagari(text))  # NFC splits क़ into क + nukta...
    return (s.replace("़", "")  # ...and the nukta goes
            .replace("ँ", "ं").replace("ॉ", "ो").replace("ॅ", "े").replace("ऑ", "ओ").replace("ॐ", "ओम")
            .lower())


def _clean(text):
    """For matching words: also without halant and doubled letters, which Hindi and Punjabi write differently
    ("कस्टमर" and "ਕਸਟਮਰ", "रक्खो" and "ਰੱਖੋ" are the same word)."""
    s = _letters(text).replace("्", "")
    return _SAME.sub(r"\1", _PAIRS.sub("", s))


_VOWELS = {"अ": "a", "आ": "aa", "इ": "i", "ई": "ee", "उ": "u", "ऊ": "oo", "ए": "e", "ऐ": "ai", "ओ": "o", "औ": "au",
           "ऋ": "ri"}
_SIGNS = {"ा": "aa", "ि": "i", "ी": "ee", "ु": "u", "ू": "oo", "ृ": "ri", "े": "e", "ै": "ai", "ो": "o", "ौ": "au"}
_CONS = {"क": "k", "ख": "kh", "ग": "g", "घ": "gh", "ङ": "n", "च": "ch", "छ": "chh", "ज": "j", "झ": "jh", "ञ": "n",
         "ट": "t", "ठ": "th", "ड": "d", "ढ": "dh", "ण": "n", "त": "t", "थ": "th", "द": "d", "ध": "dh", "न": "n",
         "प": "p", "फ": "f", "ब": "b", "भ": "bh", "म": "m", "य": "y", "र": "r", "ल": "l", "ळ": "l", "व": "v",
         "श": "sh", "ष": "sh", "स": "s", "ह": "h"}


def to_latin(text):
    """Hindi (or Punjabi) letters in English letters, roughly as they sound: "ह्यूस्टन" -> "hyoostan"."""
    text = _letters(text)
    out, i = [], 0
    while i < len(text):
        c = text[i]
        if c in _CONS:
            out.append(_CONS[c])
            nxt = text[i + 1] if i + 1 < len(text) else ""
            if nxt in _SIGNS:
                out.append(_SIGNS[nxt])
                i += 1
            elif nxt == "्":
                i += 1
            elif nxt and (nxt in _CONS or nxt == "ं"):
                out.append("a")  # the "a" every letter carries, but not at the end of a word
        elif c in _VOWELS:
            out.append(_VOWELS[c])
        elif c == "ं":
            out.append("n")
        elif c == "ः":
            out.append("h")
        elif c in "।॥":
            out.append(".")
        elif "०" <= c <= "९":
            out.append(str(ord(c) - 0x966))
        else:
            out.append(c)
        i += 1
    return "".join(out)


# ------------------------------------------------------------------ searching in English
# Google (and Tavily) are always asked in English: Hindi and Punjabi words for what you want to know are turned into
# English ones, letters spelled out ("एबीसी") become "ABC", and names are written in English letters ("ह्यूस्टन" ->
# "hyoostan", which Google understands). Words like "का", "बताओ", "सर्च करो" are left out.
_LETTER_NAMES = {"ए": "a", "बी": "b", "सी": "c", "डी": "d", "ई": "e", "एफ": "f", "जी": "g", "एच": "h", "आई": "i",
                 "जे": "j", "के": "k", "एल": "l", "एम": "m", "एन": "n", "ओ": "o", "पी": "p", "क्यू": "q", "आर": "r",
                 "एस": "s", "टी": "t", "यू": "u", "वी": "v", "डब्ल्यू": "w", "डबल्यू": "w", "एक्स": "x", "वाई": "y",
                 "जेड": "z", "ज़ेड": "z"}
_EN_WORDS = {
    "मालिक": "owner", "ओनर": "owner", "मालक": "owner", "कौन": "who", "कौण": "who", "क्या": "what", "की": "",
    "कहाँ": "where", "कहां": "where", "किथे": "where", "कित्थे": "where", "कब": "when", "कदों": "when", "कैसे": "how",
    "किवें": "how", "कितना": "how much", "कितने": "how many", "कितनी": "how many", "किन्ने": "how many",
    "फोन": "phone", "फ़ोन": "phone", "नंबर": "number", "नम्बर": "number", "पता": "address", "एड्रेस": "address",
    "ऐड्रेस": "address", "ईमेल": "email", "मेल": "email", "वेबसाइट": "website", "साइट": "site", "कंपनी": "company",
    "कम्पनी": "company", "ट्रकिंग": "trucking", "ट्रक": "truck", "ट्रांसपोर्ट": "transport",
    "ट्रांसपोर्टेशन": "transportation", "लॉजिस्टिक्स": "logistics", "लोजिस्टिक्स": "logistics",
    "लॉजिस्टिक": "logistics", "फ्रेट": "freight", "फ़्रेट": "freight", "शिपिंग": "shipping", "एक्सप्रेस": "express",
    "लाइन्स": "lines", "लाइंस": "lines", "कैरियर": "carrier", "कैरियर्स": "carriers", "ब्रोकर": "broker", "एमसी": "MC",
    "डॉट": "DOT", "डीओटी": "DOT", "रेट": "rate", "रेट्स": "rates", "रिव्यू": "reviews", "रिव्यूज": "reviews",
    "मौसम": "weather", "वेदर": "weather", "आज": "today", "अज्ज": "today", "कल": "tomorrow", "खबर": "news",
    "न्यूज़": "news", "इंक": "Inc", "एलएलसी": "LLC", "कॉर्प": "Corp", "सीईओ": "CEO", "ऑफिस": "office",
    "दफ्तर": "office", "पोर्ट": "port", "कीमत": "price", "दाम": "price", "प्राइस": "price", "डीजल": "diesel",
    "इंश्योरेंस": "insurance", "बीमा": "insurance", "नाम": "name", "शहर": "city", "स्टेट": "state",
    "कंटेनर": "container", "रेल": "rail", "यार्ड": "yard", "वेयरहाउस": "warehouse", "गोदाम": "warehouse",
    "डिस्पैच": "dispatch", "टाइम": "time", "दूरी": "distance", "मील": "miles", "ऑनलाइन": "online",
    "डिटेल्स": "details", "डिटेल": "details", "तक": "to", "और": "and",
    # left out: grammar words and "search", "tell me"
    "से": "", "ते": "", "दा": "", "दी": "", "दे": "", "का": "", "के": "", "को": "", "में": "", "मे": "", "पर": "",
    "पे": "", "है": "", "हैं": "", "हो": "", "था": "", "थी": "", "बारे": "", "बारा": "", "बताओ": "", "बताइए": "",
    "बता": "", "दो": "", "करो": "", "कर": "", "करना": "", "दिओ": "", "दियो": "", "दसो": "", "दस्सो": "", "सर्च": "",
    "सरच": "", "गूगल": "", "गुगल": "", "ढूंढो": "", "ढूंढ": "", "खोजो": "", "खोज": "", "लभो": "", "लभ": "", "जी": "",
    "प्लीज": "", "नूं": "", "विच": "", "वाले": "", "वाला": "", "वाली": "", "एक": "", "यह": "", "ये": "", "उस": "",
    "इस": "", "इंटरनेट": "", "लिए": "", "लई": "", "चाहिए": "", "जानकारी": "", "चोमू": "", "चोमु": "", "पर्": "",
}
_EN_WORDS_CLEAN = {_clean(k): v for k, v in _EN_WORDS.items()}
_LETTERS_CLEAN = sorted(((_clean(k), v) for k, v in _LETTER_NAMES.items()), key=lambda kv: -len(kv[0]))
_QUESTION_WORDS = ("who", "what", "where", "when", "how", "how many", "how much")


def _spelled(word):
    """ "एबीसी" -> "ABC" (two or more letters said one after the other), else None."""
    out, i = [], 0
    while i < len(word):
        for name, letter in _LETTERS_CLEAN:
            if word.startswith(name, i):
                out.append(letter)
                i += len(name)
                break
        else:
            return None
    return "".join(out).upper() if len(out) >= 2 else None


def search_english(text, spell=None):
    """What to search for, in English. English text comes back as it is. spell: turns a run of other Hindi words
    (names) into English letters; assistant.py passes chomu_details.english_letters, which knows how cities and freight
    words are spelt ("ह्यूस्टन" -> "Houston"). Without it, words are spelled out by sound."""
    text = " ".join(str(text or "").split())
    if not has_indic(text):
        return text
    words, asks, run = [], [], []

    def flush():
        if run:
            name = " ".join(run)
            try:
                words.append(spell(name) if spell else to_latin(name))
            except Exception:  # noqa: BLE001 - a word it cannot spell: by sound
                words.append(to_latin(name))
            run.clear()
    for raw in re.split(r"[\s,।॥?!;:\"'‘’“”()]+", text):
        if not raw:
            continue
        if not has_indic(raw):
            flush()
            words.append(raw)
            continue
        w = _clean(raw)
        if w in _EN_WORDS_CLEAN:
            flush()
            en = _EN_WORDS_CLEAN[w]
            if en in _QUESTION_WORDS:
                asks.append(en)
            elif en:
                words.append(en)
            continue
        letters = _spelled(w)
        if letters:
            flush()
            words.append(letters)
            continue
        run.append(raw)
    flush()
    out = " ".join(dict.fromkeys(asks)) + " " + " ".join(words)  # "who owner ABC trucking"
    return " ".join(out.split())


def _skeleton(s):
    """How a word sounds, roughly: its consonants. "houston" and "hyoostan" are both "hstn"."""
    s = re.sub(r"[^a-z]", "", s.lower())
    if not s:
        return ""
    for a, b in (("ch", "C"), ("ph", "f"), ("sh", "s"), ("kh", "k"), ("gh", "g"), ("th", "t"), ("dh", "d"),
                 ("bh", "b"), ("jh", "j"), ("ck", "k"), ("q", "k"), ("c", "k"), ("x", "ks"), ("w", "v"), ("z", "j")):
        s = s.replace(a, b)
    head, rest = s[0], re.sub(r"[aeiouyh]", "", s[1:])
    return re.sub(r"(.)\1+", r"\1", head + rest)


def _plain(s):
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", to_latin(s)).split())


def _alike(said, target):
    """How much two words (or a few) sound alike, 0 to 1."""
    a, b = said.replace(" ", ""), target.replace(" ", "")
    if not a or not b:
        return 0.0
    full = difflib.SequenceMatcher(None, a, b).ratio()
    sa, sb = _skeleton(a), _skeleton(b)
    # by sound only for names with enough consonants to tell them apart
    sound = difflib.SequenceMatcher(None, sa, sb).ratio() if len(sb) >= 5 or (len(sb) >= 3 and full >= 0.4) else 0.0
    return max(full, sound)


def best_name(words, names, cutoff=0.8):
    """The one name in names that words (or a few of them in a row) sound like, and where they were in words;
    (None, None) if none fits clearly, or two different names fit about as well."""
    scored = []
    for name in names:
        target = _plain(name.split(",")[0])  # "Savannah, GA": "savannah"
        if not target:
            continue
        n = len(target.split())
        best = (0.0, None)
        for size in sorted({n, n + 1, max(1, n - 1)}):
            for i in range(0, len(words) - size + 1):
                score = _alike(_plain(" ".join(words[i:i + size])), target)
                if score > best[0]:
                    best = (score, (i, i + size))
        if best[0] >= cutoff:
            scored.append((best[0], name, best[1]))
    scored.sort(key=lambda x: -x[0])
    if not scored or (len(scored) > 1 and scored[1][0] >= scored[0][0] - 0.05):
        return None, None
    return scored[0][1], scored[0][2]


# ------------------------------------------------------------------ words
def _any(*words):
    return "(?:" + "|".join(sorted({_clean(w) for w in words}, key=len, reverse=True)) + ")"


NAME_WORDS = _any("चोमू", "चोमु", "चौमू", "छोमू", "जोमू", "शोमू", "चमू", "चो मू", "चुमू", "चूमू", "chomu", "chomoo")
FILLER = _any(NAME_WORDS, "जी", "जरा", "प्लीज", "प्लीज़", "please", "भाई", "भाजी", "यार", "ओए", "ओ", "हे", "hey", "ji",
              "zara", "कृपया", "मेहरबानी करके", "kindly", "ना", "तो", "थोड़ा", "बस", "अरे", "ओके", "ok", "okay")
CARRIER = _any("कैरियर्स", "कैरियर", "करियर्स", "करियर", "कैरिअर्स", "कैरिअर", "कैरीअर", "कैरीअरां", "कैरियरां",
               "कैरिअरां", "कैरियरों", "कैरियरस", "कैरीयर", "कैरीयरां", "carriers", "carrier", "kairiyar")
CUSTOMER = _any("कस्टमर्स", "कस्टमर", "कस्टमरां", "कस्टमरों", "कसटमर", "कसटमरां", "कस्टमरस", "ग्राहकों", "ग्राहक", "गाहकां",
                "गाहक", "customers", "customer", "grahak", "क्लाइंट्स", "क्लाइंट", "कलाइंट", "clients", "client")
SEND = _any("भेजो", "भेज दो", "भेज दे", "भेज दियो", "भेज दिओ", "भेज दीजिए", "भेजिए", "भेजें", "भेजना", "भेज", "भेजणा",
            "सेंड करो", "सेंड कर दो", "सेंड", "सैंड करो", "सैंड कर दो", "सैंड", "bhejo", "bhej do", "bhej",
            "send karo", "send kar do", "send", "ईमेल करो", "ईमेल कर दो", "मेल करो", "मेल कर दो", "email karo", "mail karo")
MY = _any("मेरे", "मेरा", "मेरी", "माय", "हमारे", "हमारा", "हमारी", "अपने", "अपना", "ਮੇਰੇ", "ਮੇਰਾ", "ਮੇਰੀ", "ਮਾਈ",
          "ਸਾਡੇ", "ਸਾਡਾ", "ਸਾਡੀ", "ਆਪਣੇ", "my", "mere", "mera", "meri", "humare", "apne")
ALL = _any("सभी", "सारे", "सारियां", "सारेयां", "सब", "सबको", "सबनूं", "सारेआं", "सारिआं", "all", "sabhi", "saare", "sab")
PAUSE = _any("पॉज़", "पॉज", "पोज", "pause", "रोक दो", "रोको", "रोक दियो", "रोक दिओ", "रोक", "roko", "rok do", "ठहरो",
             "होल्ड")
STOP = _any("बंद करो", "बंद कर दो", "बंद", "स्टॉप", "स्टाप", "सटाप", "खत्म करो", "ख़त्म करो", "stop", "band karo")
CONTINUE = _any("जारी रखो", "जारी रक्खो", "जारी करो", "चालू करो", "चालू कर दो", "चालू", "फिर से भेजो", "फिर से शुरू",
                "दोबारा शुरू", "दुबारा शुरू", "फेर शुरू", "फिर शुरू", "कंटिन्यू", "कंटीन्यू", "कनटिनियू", "रिज़्यूम",
                "continue", "resume", "jaari rakho", "chalu karo", "बाकी भेजो", "बाकी भेज दो", "बचे हुए भेजो",
                "बाकी ईमेल भेजो", "बाकी ईमेलें भेजो", "बाकी ईमेलां भेजो", "बाकी दियां भेजो", "बाकी भेज दियो")
SENDING = _any("सेंड", "सेंडिंग", "सैंड", "सैंडिंग", "भेजना", "भेजणा", "ईमेल", "ईमेलां", "ईमेलें", "मेल", "send",
               "sending", "email", "emails", "भेजने", "मेलां")
TODAY = _any("आज", "अज्ज", "अज", "aaj", "ajj", "today")
HOW_MANY = _any("कितने", "कितनी", "कितना", "किन्ने", "किन्नी", "किंने", "किंनी", "किन्नियां", "किंनीआं", "किंनियां",
                "किन्नीआं", "kitne", "kitni", "kinne", "kinni", "how many")
GOOGLE = _any("गूगल", "गुगल", "google")
SEARCH = _any("सर्च करो", "सर्च कर दो", "सर्च करना", "सर्च", "सरच", "ढूंढो", "ढूंढ दो", "ढूंढ़ो", "खोजो", "खोज दो", "लभो",
              "लब्भो", "लभ दो", "search karo", "search", "dhoondo", "khojo")
OPEN = _any("खोलो", "खोल दो", "खोल्हो", "खोल्ह दो", "दिखाओ", "दिखा दो", "विखाओ", "दिखाउ", "ले चलो", "पर जाओ",
            "ते जाओ", "खोल", "kholo", "dikhao", "open", "show")
PAGES = [("carrier list", _any("कैरियर लिस्ट", "करियर लिस्ट", "कैरीअर लिस्ट", "कैरियर सूची", "carrier list", "कैरियर",
                               "कैरीअर")),
         ("customer list", _any("कस्टमर लिस्ट", "कसटमर लिस्ट", "ग्राहक सूची", "customer list", "कस्टमर", "कसटमर",
                                "ग्राहक")),
         ("history", _any("हिस्ट्री", "हिसटरी", "इतिहास", "history")),
         ("templates", _any("टेम्पलेट्स", "टेम्पलेट", "टेंपलेट्स", "टेंपलेट", "टैंपलेट", "templates", "template")),
         ("settings", _any("सेटिंग्स", "सेटिंग", "सैटिंग्स", "सैटिंगज़", "सैटिंग", "settings", "setting")),
         ("bounced", _any("बाउंस", "बाऊंस", "डू नॉट ईमेल", "bounced", "bounces")),
         ("send page", _any("सेंड पेज", "सैंड पेज", "भेजने वाला पेज", "send page"))]
LANGUAGE_WORDS = {"hi": _any("हिंदी", "हिन्दी", "hindi"), "pa": _any("पंजाबी", "पञ्जाबी", "punjabi", "panjabi"),
                  "en": _any("इंग्लिश", "अंग्रेज़ी", "अंग्रेजी", "अंगरेजी", "english")}
IN_LANGUAGE = _any("में", "मे", "विच", "विच्च", "वि", "mein", "me", "main", "vich", "wich", "बोलो", "bolo", "speak",
                   "talk", "बात", "गल्ल", "गल", "जवाब", "reply", "answer", "switch", "change")
PARTICLES = {_clean(w) for w in (
    "के", "को", "में", "मे", "से", "पर", "वाले", "वाला", "वाली", "वालियां", "दे", "नूं", "नु", "विच", "विच्च", "ते", "लिए",
    "लई", "वास्ते", "का", "की", "है", "हैं", "हो", "करो", "कर", "दो", "दिओ", "पोर्ट", "पोरट", "ग्रुप", "गरुप", "उन",
    "उनको", "एक", "यह", "ये", "वह", "इस", "उस", "दा", "दी", "द", "टू", "इन", "ऑन", "फॉर", "एट", "ऑफ", "अ", "ए", "पोर्ट्स",
    "ईमेल", "मेल", "ईमेलां", "port", "ports", "group", "nu", "ko", "ke", "mein", "vich", "te", "the", "to", "in", "at",
    "for", "of", "a", "an", "email", "emails", "mail", "please", "now", "अभी", "हुण", "हुन", "abhi")}
ROMAN_HINT_RE = re.compile(r"\b(?:karo|kar do|bhejo|bhej|kitne|kitni|kinne|kinni|aaj|ajj|mein|vich|roko|rok do"
                           r"|band karo|chalu|jaari|kholo|dikhao|batao|dasso|chup|naam|shukriya|dhanyavaad|namaste"
                           r"|sat sri akal|grahak|sabhi|saare|baat)\b", re.I)


def worth_translating(text):
    return has_indic(text) or bool(ROMAN_HINT_RE.search(text or ""))


def _has(pattern, text):
    return re.search(rf"(?<![{DEVA}a-z]){pattern}(?![{DEVA}a-z])", text) is not None


def _drop(pattern, text):
    return re.sub(rf"(?<![{DEVA}a-z]){pattern}(?![{DEVA}a-z])", " ", text)


def _words(text):
    return [w for w in re.split(rf"[^{DEVA}a-z0-9@._-]+", text) if w.strip("._-") and w not in PARTICLES]


EMAIL_RE = re.compile(r"[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}")


def _email(text):
    s = re.sub(r"\s+(?:at|एट|ऐट|ऍट|ਐਟ|attherate|एट द रेट)\s+", "@", " " + text + " ")
    s = re.sub(r"\s+(?:dot|डॉट|डोट|डाट)\s+", ".", s)
    s = re.sub(r"\s*([@.])\s*", r"\1", s)
    m = EMAIL_RE.search(s)
    return m.group(0) if m else ""


def language_switch(text):
    """"speak Hindi", "हिंदी में बात करो", "Punjabi vich gall karo", "switch to English": the language asked for."""
    s = _clean(text)
    if len(s.split()) > 8:
        return None
    for lang, pat in LANGUAGE_WORDS.items():
        if _has(pat, s) and _has(IN_LANGUAGE, s):
            return lang
    return None


SWITCHED = {"hi": "Okay, I'll speak Hindi now.", "pa": "Okay, I'll speak Punjabi now.",
            "en": "Okay, I'll speak English now."}


def to_english(text, facts):
    """What was said in Hindi or Punjabi, as an English command Chomu understands; "" for just his name; None when
    it is not a command (then it is looked up as a question, in the words that were used)."""
    s = _clean(text)
    s = re.sub(r"[।॥?!,;:\"'‘’“”()]+", " ", s)
    s = " ".join(s.split())
    s = re.sub(rf"^(?:{FILLER}\s*)+", "", s)
    s = re.sub(rf"(?:\s*{FILLER})+$", "", s).strip()
    if not s:
        return ""

    if re.fullmatch(_any("चुप", "चुप करो", "चुप हो जाओ", "चुप कर", "रुको", "रुक जाओ", "रहने दो", "कुछ नहीं", "बस करो",
                         "ठीक है बस", "कोई गल्ल नहीं", "कोई गल नहीं", "रुक", "रोको", "रोक", "ठहरो", "बंद करो", "बंद",
                         "stop", "chup", "ruko", "रहन दो"), s):
        return "stop"
    if _has(_any("नाम", "नां", "naam"), s) and _has(_any("तुम्हारा", "तेरा", "आपका", "तुहाडा", "तुसीं", "तुम", "तू",
                                                        "tumhara", "tera", "aapka"), s):
        return "what's your name"
    if _has(_any("कौन हो", "कौन है तू", "कौन हो तुम", "कौण हो", "कौण हैं"), s):
        return "who are you"
    if re.match(_any("नमस्ते", "नमस्कार", "हेलो", "हैलो", "हाय", "सत श्री अकाल", "सत स्री अकाल", "सत् श्री अकाल",
                     "सति स्री अकाल", "namaste", "sat sri akal", "राम राम", "hello", "hi"), s) and len(s.split()) <= 5:
        return "hi"
    if _has(_any("धन्यवाद", "धंनवाद", "धन्नवाद", "शुक्रिया", "थैंक यू", "थैंक्स", "थैंक", "मेहरबानी", "shukriya",
                 "dhanyavaad", "thank you", "thanks"), s) and len(s.split()) <= 5:
        return "thanks"
    if _has(_any("मदद", "हेल्प", "help", "madad"), s) or _has(_any("क्या कर सकते", "की कर सकदे", "क्या कर सकता",
                                                                     "की कर सकदा"), s):
        return "help"

    # Google: the words to look up stay as they were said (Google understands Hindi and Punjabi)
    if _has(GOOGLE, s) or _has(SEARCH, s):
        rest = _drop(SEARCH, _drop(GOOGLE, s))
        rest = _drop(_any("पर", "ते", "में", "विच", "करो", "कर दो", "ढूंढो", "ढूंढ दो", "खोजो", "सर्च", "सरच", "search",
                          "करना", "लभो", "लब्भो", "लभ्भो", "लभ दो", "dhoondo", "karo", "kar do", "खोलो", "खोल्हो",
                          "खोल दो", "on", "पे"), rest)
        rest = " ".join(rest.split())
        if rest in ("", "इसे", "इसको", "यह", "ये", "इहनूं", "इसनूं", "it", "isko", "ise", "इह", "इस"):
            return "google it"
        return "google " + _original_words(text, rest)

    lane = ("carriers" if _has(CARRIER, s) and not _has(CUSTOMER, s) else
            "customers" if _has(CUSTOMER, s) and not _has(CARRIER, s) else "")

    # numbers
    if _has(TODAY, s) and (_has(HOW_MANY, s) or _has(_any("गए", "गई", "गईं", "गया", "गईआं", "गइयां", "गये", "गईयां"), s)) \
            and _has(SENDING, s):
        return "how many emails went out today"
    if _has(_any("स्टेटस", "सटेटस", "status", "कैसा चल", "कैसी चल", "किवें चल", "किदां चल", "किद्दां चल", "कहां तक",
                 "कित्थे तक", "कितना हुआ", "कितनी गई", "कितनी हो गई", "कितने हो गए", "कितने गए"), s) and not _has(TODAY, s):
        return "how's the send going"
    if _has(HOW_MANY, s) and _has(CARRIER, s):
        rest = _drop(HOW_MANY, _drop(CARRIER, s))
        rest = _drop(_any("हैं", "है", "ने", "हन", "हो", "are", "there", "addresses", "पते", "ईमेल", "लिस्ट", "list"), rest)
        words = _words(rest)
        if not words:
            return "how many carriers are there"
        port, _span = best_name(words, [p["name"] for p in facts.ports()])
        return f"how many carriers in {port or ' '.join(_original_list(text, words))}"

    # sends already going
    if _has(PAUSE, s) and not _has(CONTINUE, s):
        return f"pause the {lane + ' ' if lane else ''}send"
    if _has(CONTINUE, s):
        return f"continue sending{' to ' + lane if lane else ''}"
    if _has(STOP, s) and (_has(SENDING, s) or lane):
        return f"stop the {lane[:-1] + ' ' if lane else ''}send"

    # other jobs
    if _has(_any("बाउंस", "बाऊंस", "bounce", "bounces"), s) and _has(_any("चेक", "चैक", "देखो", "check", "वेखो", "जांचो",
                                                                           "दिखाओ", "चैक्क"), s):
        return "check for bounces"
    if _has(_any("टेस्ट", "टैस्ट", "test"), s) and (_has(SEND, s) or _has(_any("करो", "कर दो", "भेजो"), s)):
        return "send me a test"
    if _has(_any("प्रीव्यू", "प्रिव्यू", "प्रीवियू", "प्रीविऊ", "preview"), s):
        return "preview"
    if not lane and _has(_any("फॉलो अप", "फॉलोअप", "फॉलो-अप", "फालो अप", "फालो-अप", "फ़ालो अप", "follow up", "follow-up",
                              "followup"), s):  # with "customers" in it, it is the template of that name
        return "follow up on the last send"
    email = _email(s)
    if email and _has(_any("डू नॉट ईमेल", "डू नॉट", "do not email", "अनसब्सक्राइब", "अनसबसक्राइब", "unsubscribe",
                           "ब्लॉक", "बलाक", "block", "दोबारा मत", "फिर से मत", "कभी मत", "मत भेजना", "ना भेजो",
                           "नहीं भेजना", "ना भेजणा"), s):
        return f"add {email} to the do not email list"
    if email and lane and _has(_any("जोड़ो", "जोड़ दो", "जोड़", "जोडो", "ऐड करो", "ऐड", "add", "शामिल करो", "jodo"), s):
        rest = _words(_drop(_any("जोड़ो", "जोड़ दो", "जोड़", "जोडो", "ऐड करो", "ऐड", "add", "शामिल करो", "करो", "jodo"),
                            _drop(CARRIER, _drop(CUSTOMER, s.replace(email, " ")))))
        rest = [w for w in rest if not re.fullmatch(r"at|dot|एट|डॉट|डोट", w) and w not in email]
        items = [p["name"] for p in (facts.ports() if lane == "carriers" else facts.groups())]
        where, _span = best_name(rest, items)
        place = where or " ".join(_original_list(text, rest))
        return f"add {lane[:-1]} {email} to {place}" if place else f"add {lane[:-1]} {email}"

    # pages
    if _has(OPEN, s):
        for page, pat in PAGES:
            if _has(pat, s):
                return f"open the {page}"

    # setting up a send: "ह्यूस्टन के कैरियर्स को रेट रिक्वेस्ट भेजो"
    if not _has(SEND, s):
        return None
    words = _words(_drop(SEND, s))
    if not lane:
        small = _clean("इसे इसको इहनूं इह ये यह it this हां हाँ हा जी हांजी ठीक है ओके ok okay haan han ji ਹਾਂ ਜੀ अब now "
                       "इन्हें इनको इहनां सब").split()
        if not words or (len(words) <= 3 and all(w in small for w in words)):
            return "send it"
        # no "carriers" or "customers": the port or group named says who it is for (or else the template)
        template, span = best_name(words, facts.templates(), cutoff=0.75)
        rest = words[:span[0]] + words[span[1]:] if span else words
        rest = [w for w in rest if not re.fullmatch(f"{ALL}|{_any('ईमेल', 'मेल', 'email', 'emails', 'को', 'नूं', 'ko', 'nu')}", w)]
        port, _a = best_name(rest, [p["name"] for p in facts.ports()]) if rest else (None, None)
        group, _b = best_name(rest, [g["name"] for g in facts.groups()]) if rest else (None, None)
        if port and not group:
            lane = "carriers"
        elif group and not port:
            lane = "customers"
        elif template and "customer" in template:
            lane = "customers"
        elif template:
            lane = "carriers"
        else:
            return None
    prepare = _any("तैयार करो", "तैयार कर दो", "सेट करो", "सेट अप", "त्यार करो", "तिआर करो", "बना दो", "बनाओ")
    verb = "prepare" if _has(prepare, s) else "send"
    last = _has(_any("पिछली", "पिछले", "पिछला", "पहले वाली", "वही", "same", "last"), s) and \
        _has(_any("शिपमेंट", "शिपमैंट", "डिटेल्स", "डिटेल", "shipment", "details", "detail", "वाली", "वाले"), s)
    rest = _drop(prepare, _drop(SEND, s))
    rest = _drop(_any("पिछली", "पिछले", "पिछला", "पहले वाली", "वही", "same", "last", "शिपमेंट", "शिपमैंट", "डिटेल्स",
                      "डिटेल", "shipment", "details", "detail", "के साथ", "नाल", "with"), rest)
    words = _words(rest)
    template, span = best_name(words, facts.templates(), cutoff=0.75)  # before "customer" goes: "customer intro"
    if span:
        words = words[:span[0]] + words[span[1]:]
    everyone = any(re.fullmatch(ALL, w) for w in words)
    mine = any(re.fullmatch(MY, w) for w in words)  # "मेरे कस्टमर्स": "my customers", not a group called "मेरे"
    words = [w for w in words if not re.fullmatch(f"{CARRIER}|{CUSTOMER}|{ALL}|{MY}", w)]
    what = f"the {template.replace('_', ' ')}" if template else "the email"
    tail = " with the last shipment" if last else ""
    if lane == "customers":
        if everyone:
            return f"{verb} {what} to all customers{tail}"
        if not words:  # Chomu works out the group: your "My customers" group, or he asks which one
            return f"{verb} {what} to {'my ' if mine else ''}customers{tail}"
        group, _span = best_name(words, [g["name"] for g in facts.groups()])
        return f"{verb} {what} to customers in {group or ' '.join(_original_list(text, words))}{tail}"
    if not words:
        return f"{verb} {what} to carriers{tail}"  # Chomu then asks which port
    port, _span = best_name(words, [p["name"] for p in facts.ports()])
    return f"{verb} {what} to carriers in {port or ' '.join(_original_list(text, words))}{tail}"


def _original_words(original, cleaned_rest):
    """The words as they were said (Punjabi letters and capitals kept), for Google and for "I couldn't find X"."""
    keep = cleaned_rest.split()
    words = [w for w in original.split() if re.sub(r"[।॥?!,;:\"'‘’“”()]+", "", _clean(w)) in keep]
    return " ".join(words) or cleaned_rest.strip()


def _original_list(original, words):
    return _original_words(original, " ".join(words)).split() or words


# ------------------------------------------------------------------ Chomu's replies
LANE = {"hi": {"carriers": "कैरियर्स", "customers": "कस्टमर्स"}, "pa": {"carriers": "ਕੈਰੀਅਰਾਂ", "customers": "ਕਸਟਮਰਾਂ"}}
KIND = {"hi": {"port": "पोर्ट", "customer group": "कस्टमर ग्रुप"}, "pa": {"port": "ਪੋਰਟ", "customer group": "ਕਸਟਮਰ ਗਰੁੱਪ"}}
HELP_TEXT = {
    "hi": ("मैं चोमू हूँ। \"चोमू\" बोलिए और फिर अपना काम, या माइक्रोफ़ोन दबाइए। मैं हिंदी, पंजाबी और अंग्रेज़ी समझता हूँ।\n\n"
           "मुझसे बात कीजिए (\"कैसे हो?\"), या किसी भी कंपनी के बारे में पूछिए, मैं वेब पर ढूँढ दूँगा: \"ABC Trucking का मालिक कौन है?\"। \"गूगल पर ABC "
           "Trucking\" बोलिए तो आपके ब्राउज़र में गूगल खुल जाएगा, अंग्रेज़ी में।\n\n"
           "काम बताइए: \"ह्यूस्टन के कैरियर्स को रेट रिक्वेस्ट भेजो\", \"सभी कस्टमर्स को ईमेल भेजो\", \"मुझे टेस्ट भेजो\", "
           "\"सेंड रोक दो\", \"सेंड जारी रखो\", \"सेंड बंद करो\", \"आज कितने ईमेल गए\", \"बाउंस चेक करो\", "
           "\"कैरियर लिस्ट खोलो\"।\n\n"
           "मैं सब भर देता हूँ और गिनती दिखाता हूँ। कोई भी ईमेल जाने से पहले स्क्रीन पर एक बॉक्स पूछता है, और सिर्फ़ आपके "
           "क्लिक से भेजना शुरू होता है। रोकना तुरंत होता है।\n\n"
           "भाषा बदलने के लिए: \"पंजाबी में बात करो\" या \"English में बात करो\"।"),
    "pa": ("ਮੈਂ ਚੋਮੂ ਹਾਂ। \"ਚੋਮੂ\" ਬੋਲੋ ਤੇ ਫਿਰ ਆਪਣਾ ਕੰਮ, ਜਾਂ ਮਾਈਕ੍ਰੋਫ਼ੋਨ ਦਬਾਓ। ਮੈਂ ਪੰਜਾਬੀ, ਹਿੰਦੀ ਤੇ ਅੰਗਰੇਜ਼ੀ ਸਮਝਦਾ ਹਾਂ।\n\n"
           "ਮੇਰੇ ਨਾਲ ਗੱਲ ਕਰੋ (\"ਕੀ ਹਾਲ ਹੈ?\"), ਜਾਂ ਕਿਸੇ ਵੀ ਕੰਪਨੀ ਬਾਰੇ ਪੁੱਛੋ, ਮੈਂ ਵੈੱਬ 'ਤੇ ਲੱਭ ਦਿਆਂਗਾ: \"ABC Trucking ਦਾ ਮਾਲਕ ਕੌਣ ਹੈ?\"। \"ਗੂਗਲ 'ਤੇ ABC "
           "Trucking\" ਬੋਲੋ ਤਾਂ ਤੁਹਾਡੇ ਬ੍ਰਾਊਜ਼ਰ ਵਿੱਚ ਗੂਗਲ ਖੁੱਲ੍ਹ ਜਾਵੇਗਾ, ਅੰਗਰੇਜ਼ੀ ਵਿੱਚ।\n\n"
           "ਕੰਮ ਦੱਸੋ: \"ਹਿਊਸਟਨ ਦੇ ਕੈਰੀਅਰਾਂ ਨੂੰ ਰੇਟ ਰਿਕਵੈਸਟ ਭੇਜੋ\", \"ਸਾਰੇ ਕਸਟਮਰਾਂ ਨੂੰ ਈਮੇਲ ਭੇਜੋ\", \"ਮੈਨੂੰ ਟੈਸਟ ਭੇਜੋ\", "
           "\"ਸੈਂਡ ਰੋਕ ਦਿਓ\", \"ਸੈਂਡ ਜਾਰੀ ਰੱਖੋ\", \"ਸੈਂਡ ਬੰਦ ਕਰੋ\", \"ਅੱਜ ਕਿੰਨੀਆਂ ਈਮੇਲਾਂ ਗਈਆਂ\", \"ਬਾਊਂਸ ਚੈੱਕ ਕਰੋ\", "
           "\"ਕੈਰੀਅਰ ਲਿਸਟ ਖੋਲ੍ਹੋ\"।\n\n"
           "ਮੈਂ ਸਭ ਭਰ ਦਿੰਦਾ ਹਾਂ ਤੇ ਗਿਣਤੀ ਦਿਖਾਉਂਦਾ ਹਾਂ। ਕੋਈ ਵੀ ਈਮੇਲ ਜਾਣ ਤੋਂ ਪਹਿਲਾਂ ਸਕ੍ਰੀਨ 'ਤੇ ਇੱਕ ਬਾਕਸ ਪੁੱਛਦਾ ਹੈ, ਤੇ ਸਿਰਫ਼ "
           "ਤੁਹਾਡੇ ਕਲਿੱਕ ਨਾਲ ਭੇਜਣਾ ਸ਼ੁਰੂ ਹੁੰਦਾ ਹੈ। ਰੋਕਣਾ ਉਸੇ ਵੇਲੇ ਹੁੰਦਾ ਹੈ।\n\n"
           "ਭਾਸ਼ਾ ਬਦਲਣ ਲਈ: \"ਹਿੰਦੀ ਵਿੱਚ ਗੱਲ ਕਰੋ\" ਜਾਂ \"English ਵਿੱਚ ਗੱਲ ਕਰੋ\"।"),
}
EXAMPLE = {"hi": "ह्यूस्टन के कैरियर्स को रेट रिक्वेस्ट भेजो", "pa": "ਹਿਊਸਟਨ ਦੇ ਕੈਰੀਅਰਾਂ ਨੂੰ ਰੇਟ ਰਿਕਵੈਸਟ ਭੇਜੋ"}


def _what(lang, what):
    """"the Rate request email" -> "Rate request ईमेल"."""
    m = re.fullmatch(r"the (.+) email", what or "")
    return (m.group(1) + " " if m else "") + ("ईमेल" if lang == "hi" else "ਈਮੇਲ")


def _status(lang, text):
    hi = lang == "hi"

    def going(m):
        lane = LANE[lang].get(m.group(1), m.group(1))
        state = {"going": "चल रही है" if hi else "ਚੱਲ ਰਹੀ ਹੈ", "paused": "रुकी हुई है" if hi else "ਰੁਕੀ ਹੋਈ ਹੈ"}[m.group(2)]
        return (f"{lane} की सेंड {state}: {m.group(4)} में से {m.group(3)} गए" if hi else
                f"{lane} ਦੀ ਸੈਂਡ {state}: {m.group(4)} ਵਿੱਚੋਂ {m.group(3)} ਗਈਆਂ")

    def cut(m):
        lane = LANE[lang].get(m.group(1), m.group(1))
        return (f"{lane} की सेंड बीच में रुक गई, {m.group(2)} बाकी हैं; Send पेज पर Continue sending दबाइए" if hi else
                f"{lane} ਦੀ ਸੈਂਡ ਵਿੱਚੇ ਰੁਕ ਗਈ, {m.group(2)} ਬਾਕੀ ਹਨ; Send ਪੇਜ 'ਤੇ Continue sending ਦਬਾਓ")

    text = re.sub(r"[Tt]he send to (\w+) is (going|paused): ([\d,]+) of ([\d,]+) sent", going, text)
    text = re.sub(r"[Tt]he send to (\w+) was cut off with ([\d,]+) left; press Continue sending on the Send page", cut, text)
    return text[:-1] + "।" if text.endswith(".") else text


def _port_counts(lang, text):
    hi = lang == "hi"
    text = re.sub(r"(?:^|(?<=; ))(.+?) has ([\d,]+) carrier address(?:es)?",
                  lambda m: f"{m.group(1)} में {m.group(2)} कैरियर पते हैं" if hi else
                  f"{m.group(1)} ਵਿੱਚ {m.group(2)} ਕੈਰੀਅਰ ਪਤੇ ਹਨ", text)
    text = re.sub(r", and (\d+) more ports match", lambda m: f", और {m.group(1)} पोर्ट भी मिलते हैं" if hi else
                  f", ਤੇ {m.group(1)} ਹੋਰ ਪੋਰਟ ਵੀ ਮਿਲਦੇ ਹਨ", text)
    return text[:-1] + "।" if text.endswith(".") else text


# (English sentence, Hindi, Punjabi): each a str.format() template with the sentence's named parts, or a function
REPLIES = [
    (r"Yes\? What would you like to know\?", "हाँ जी? बताइए, क्या जानना है?", "ਹਾਂ ਜੀ? ਦੱਸੋ, ਕੀ ਜਾਣਨਾ ਹੈ?"),
    (r"I'm Chomu, your Carrier Mailer helper!.*",
     "मैं चोमू हूँ, आपका Carrier Mailer सहायक! किसी भी कंपनी के बारे में पूछिए, या काम बताइए, जैसे \"{ex}\"।",
     "ਮੈਂ ਚੋਮੂ ਹਾਂ, ਤੁਹਾਡਾ Carrier Mailer ਸਹਾਇਕ! ਕਿਸੇ ਵੀ ਕੰਪਨੀ ਬਾਰੇ ਪੁੱਛੋ, ਜਾਂ ਕੰਮ ਦੱਸੋ, ਜਿਵੇਂ \"{ex}\"।"),
    (r"Hi(?P<name> [^!]+)?! I'm Chomu\. What would you like to know\?.*",
     "नमस्ते{name}! मैं चोमू हूँ। बताइए, क्या जानना है? आप किसी भी कंपनी के बारे में पूछ सकते हैं।",
     "ਸਤ ਸ੍ਰੀ ਅਕਾਲ{name}! ਮੈਂ ਚੋਮੂ ਹਾਂ। ਦੱਸੋ, ਕੀ ਜਾਣਨਾ ਹੈ? ਤੁਸੀਂ ਕਿਸੇ ਵੀ ਕੰਪਨੀ ਬਾਰੇ ਪੁੱਛ ਸਕਦੇ ਹੋ।"),
    (r"You're welcome\..*", "कोई बात नहीं। और कुछ चाहिए तो बताइए।", "ਕੋਈ ਗੱਲ ਨਹੀਂ। ਹੋਰ ਕੁਝ ਚਾਹੀਦਾ ਹੋਵੇ ਤਾਂ ਦੱਸੋ।"),
    (r"I'm Chomu\. Say \"Chomu\" and then what you want.*", "{help}", "{help}"),
    (r"(?:Chat with me, ask|Ask) me about any company, or tell me what to do, like: send the rate request.*",
     "किसी भी कंपनी के बारे में पूछिए, या काम बताइए, जैसे: {ex}। मैं सब तैयार कर देता हूँ, और भेजने के लिए आप स्क्रीन पर "
     "Send दबाते हैं।",
     "ਕਿਸੇ ਵੀ ਕੰਪਨੀ ਬਾਰੇ ਪੁੱਛੋ, ਜਾਂ ਕੰਮ ਦੱਸੋ, ਜਿਵੇਂ: {ex}। ਮੈਂ ਸਭ ਤਿਆਰ ਕਰ ਦਿੰਦਾ ਹਾਂ, ਤੇ ਭੇਜਣ ਲਈ ਤੁਸੀਂ ਸਕ੍ਰੀਨ 'ਤੇ Send "
     "ਦਬਾਉਂਦੇ ਹੋ।"),
    (r"I don't delete anything.*",
     "मैं कुछ भी डिलीट नहीं करता, ताकि गलती से कुछ न मिटे। यह पेज पर खुद कीजिए: जैसे \"कैरियर लिस्ट खोलो\" बोलिए।",
     "ਮੈਂ ਕੁਝ ਵੀ ਡਿਲੀਟ ਨਹੀਂ ਕਰਦਾ, ਤਾਂ ਜੋ ਗਲਤੀ ਨਾਲ ਕੁਝ ਨਾ ਮਿਟੇ। ਇਹ ਪੇਜ 'ਤੇ ਆਪ ਕਰੋ: ਜਿਵੇਂ \"ਕੈਰੀਅਰ ਲਿਸਟ ਖੋਲ੍ਹੋ\" ਬੋਲੋ।"),
    (r"I can set that up for you\..*",
     "मैं यह तैयार कर सकता हूँ। जैसे बोलिए: \"{ex}\", \"सभी कस्टमर्स को ईमेल भेजो\" या \"पिछली सेंड का फॉलो अप\"।",
     "ਮੈਂ ਇਹ ਤਿਆਰ ਕਰ ਸਕਦਾ ਹਾਂ। ਜਿਵੇਂ ਬੋਲੋ: \"{ex}\", \"ਸਾਰੇ ਕਸਟਮਰਾਂ ਨੂੰ ਈਮੇਲ ਭੇਜੋ\" ਜਾਂ \"ਪਿਛਲੀ ਸੈਂਡ ਦਾ ਫ਼ਾਲੋ ਅੱਪ\"।"),
    (r"Here's the (?P<x>.+) page\.", "यह रहा {x} पेज।", "ਆਹ ਲਓ {x} ਪੇਜ।"),
    (r"Here's the (?P<x>.+) template\.", "यह रहा {x} टेम्पलेट।", "ਆਹ ਲਓ {x} ਟੈਂਪਲੇਟ।"),
    (r"Here's the preview\. Nothing is sent yet\.", "यह रहा प्रीव्यू। अभी कुछ नहीं भेजा गया।",
     "ਆਹ ਲਓ ਪ੍ਰੀਵਿਊ। ਹਾਲੇ ਕੁਝ ਨਹੀਂ ਭੇਜਿਆ ਗਿਆ।"),
    (r"Sorry, I didn't get that\..*", "माफ़ कीजिए, मैं समझ नहीं पाया। किसी कंपनी के बारे में पूछिए, या \"मदद\" बोलिए।",
     "ਮਾਫ਼ ਕਰਨਾ, ਮੈਂ ਸਮਝ ਨਹੀਂ ਸਕਿਆ। ਕਿਸੇ ਕੰਪਨੀ ਬਾਰੇ ਪੁੱਛੋ, ਜਾਂ \"ਮਦਦ\" ਬੋਲੋ।"),
    (r"I've opened Google for that in your browser\. For answers I can read out.*",
     "मैंने आपके ब्राउज़र में गूगल खोल दिया है। बोलकर जवाब सुनने के लिए Settings में, Chomu के नीचे, मुफ़्त Tavily key डालिए।",
     "ਮੈਂ ਤੁਹਾਡੇ ਬ੍ਰਾਊਜ਼ਰ ਵਿੱਚ ਗੂਗਲ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ। ਬੋਲ ਕੇ ਜਵਾਬ ਸੁਣਨ ਲਈ Settings ਵਿੱਚ, Chomu ਹੇਠਾਂ, ਮੁਫ਼ਤ Tavily key ਪਾਓ।"),
    (r"I've opened Google for that in your browser\.(?P<x>.*)", "मैंने आपके ब्राउज़र में गूगल खोल दिया है।{x}",
     "ਮੈਂ ਤੁਹਾਡੇ ਬ੍ਰਾਊਜ਼ਰ ਵਿੱਚ ਗੂਗਲ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।{x}"),
    (r"I've opened Google for that\.", "गूगल खोल दिया है।", "ਗੂਗਲ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।"),
    (r"Okay! I've opened Google for that\.", "ठीक है! गूगल खोल दिया है।", "ਠੀਕ ਹੈ! ਗੂਗਲ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।"),
    (r"I've opened Google for \"(?P<x>.+)\" in your browser\.", "मैंने आपके ब्राउज़र में \"{x}\" के लिए गूगल खोल दिया है।",
     "ਮੈਂ ਤੁਹਾਡੇ ਬ੍ਰਾਊਜ਼ਰ ਵਿੱਚ \"{x}\" ਲਈ ਗੂਗਲ ਖੋਲ੍ਹ ਦਿੱਤਾ ਹੈ।"),
    (r"What should I search Google for\?.*", "गूगल पर क्या ढूँढूँ? जैसे बोलिए: \"गूगल पर ABC Trucking\"।",
     "ਗੂਗਲ 'ਤੇ ਕੀ ਲੱਭਾਂ? ਜਿਵੇਂ ਬੋਲੋ: \"ਗੂਗਲ 'ਤੇ ABC Trucking\"।"),
    (r"Okay, let me check it first\.", "ठीक है, पहले मैं इसे जाँच लेता हूँ।", "ਠੀਕ ਹੈ, ਪਹਿਲਾਂ ਮੈਂ ਇਹਨੂੰ ਚੈੱਕ ਕਰ ਲੈਂਦਾ ਹਾਂ।"),
    (r"Okay, a test email to you\.", "ठीक है, आपको एक टेस्ट ईमेल।", "ਠੀਕ ਹੈ, ਤੁਹਾਨੂੰ ਇੱਕ ਟੈਸਟ ਈਮੇਲ।"),
    (r"Which email address\? Say or type it.*", "कौन सा ईमेल पता? बोलिए या लिखिए, जैसे john@abc.com।",
     "ਕਿਹੜਾ ਈਮੇਲ ਪਤਾ? ਬੋਲੋ ਜਾਂ ਲਿਖੋ, ਜਿਵੇਂ john@abc.com।"),
    (r"Which email address\? Say it like.*", "कौन सा ईमेल पता? ऐसे बोलिए: john at abc dot com, या लिख दीजिए।",
     "ਕਿਹੜਾ ਈਮੇਲ ਪਤਾ? ਇੰਝ ਬੋਲੋ: john at abc dot com, ਜਾਂ ਲਿਖ ਦਿਓ।"),
    (r"Okay\.", "ठीक है।", "ਠੀਕ ਹੈ।"),
    (r"Tell me the email address and where it goes.*",
     "ईमेल पता और उसे कहाँ जोड़ना है, बताइए, जैसे \"कैरियर john at abc dot com को ह्यूस्टन में जोड़ो\"।",
     "ਈਮੇਲ ਪਤਾ ਤੇ ਉਹਨੂੰ ਕਿੱਥੇ ਜੋੜਨਾ ਹੈ, ਦੱਸੋ, ਜਿਵੇਂ \"ਕੈਰੀਅਰ john at abc dot com ਨੂੰ ਹਿਊਸਟਨ ਵਿੱਚ ਜੋੜੋ\"।"),
    (r"Okay, pausing\.", "ठीक है, रोक रहा हूँ।", "ਠੀਕ ਹੈ, ਰੋਕ ਰਿਹਾ ਹਾਂ।"),
    (r"Checking your mailbox for bounces and replies\.", "आपके मेलबॉक्स में बाउंस और जवाब देख रहा हूँ।",
     "ਤੁਹਾਡੇ ਮੇਲਬਾਕਸ ਵਿੱਚ ਬਾਊਂਸ ਤੇ ਜਵਾਬ ਦੇਖ ਰਿਹਾ ਹਾਂ।"),
    (r"I couldn't find a template called (?P<x>.+?)\. Your templates: (?P<y>.+?)\.?",
     "{x} नाम का कोई टेम्पलेट नहीं मिला। आपके टेम्पलेट: {y}।", "{x} ਨਾਮ ਦਾ ਕੋਈ ਟੈਂਪਲੇਟ ਨਹੀਂ ਲੱਭਿਆ। ਤੁਹਾਡੇ ਟੈਂਪਲੇਟ: {y}।"),
    (r"Okay! Setting up a follow-up of your last send\.", "ठीक है! आपकी पिछली सेंड का फॉलो-अप तैयार कर रहा हूँ।",
     "ਠੀਕ ਹੈ! ਤੁਹਾਡੀ ਪਿਛਲੀ ਸੈਂਡ ਦਾ ਫ਼ਾਲੋ-ਅੱਪ ਤਿਆਰ ਕਰ ਰਿਹਾ ਹਾਂ।"),
    (r"I couldn't find a (?P<k>port|customer group) called (?P<x>.+?)\. To start a new one, add it on the "
     r"(?P<p>Carrier|Customer) list page\.",
     lambda m, l: f"{m['x']} नाम का कोई {KIND[l][m['k']]} नहीं मिला। नया बनाने के लिए उसे {m['p']} list पेज पर जोड़िए।",
     lambda m, l: f"{m['x']} ਨਾਮ ਦਾ ਕੋਈ {KIND[l][m['k']]} ਨਹੀਂ ਲੱਭਿਆ। ਨਵਾਂ ਬਣਾਉਣ ਲਈ ਉਹਨੂੰ {m['p']} list ਪੇਜ 'ਤੇ ਜੋੜੋ।"),
    (r"Which (?P<k>port|customer group): (?P<x>.+)\?", lambda m, l: f"कौन सा {KIND[l][m['k']]}: {m['x']}?",
     lambda m, l: f"ਕਿਹੜਾ {KIND[l][m['k']]}: {m['x']}?"),
    (r"Which port should it go to\?.*", "किस पोर्ट पर भेजना है? जैसे बोलिए: {ex}।", "ਕਿਹੜੇ ਪੋਰਟ 'ਤੇ ਭੇਜਣਾ ਹੈ? ਜਿਵੇਂ ਬੋਲੋ: {ex}।"),
    (r"I couldn't find a port called (?P<x>.+) in your carrier list\.",
     "आपकी कैरियर लिस्ट में {x} नाम का कोई पोर्ट नहीं मिला।", "ਤੁਹਾਡੀ ਕੈਰੀਅਰ ਲਿਸਟ ਵਿੱਚ {x} ਨਾਮ ਦਾ ਕੋਈ ਪੋਰਟ ਨਹੀਂ ਲੱਭਿਆ।"),
    (r"Okay! Setting up (?P<w>.+?) to carriers at (?P<x>.+)\.",
     lambda m, l: f"ठीक है! {m['x']} के कैरियर्स के लिए {_what(l, m['w'])} तैयार कर रहा हूँ।",
     lambda m, l: f"ਠੀਕ ਹੈ! {m['x']} ਦੇ ਕੈਰੀਅਰਾਂ ਲਈ {_what(l, m['w'])} ਤਿਆਰ ਕਰ ਰਿਹਾ ਹਾਂ।"),
    (r"Okay! Setting up (?P<w>.+?) to all your customers\.",
     lambda m, l: f"ठीक है! सभी कस्टमर्स के लिए {_what(l, m['w'])} तैयार कर रहा हूँ।",
     lambda m, l: f"ਠੀਕ ਹੈ! ਸਾਰੇ ਕਸਟਮਰਾਂ ਲਈ {_what(l, m['w'])} ਤਿਆਰ ਕਰ ਰਿਹਾ ਹਾਂ।"),
    (r"Okay! Setting up (?P<w>.+?) to customers in (?P<x>.+)\.",
     lambda m, l: f"ठीक है! {m['x']} के कस्टमर्स के लिए {_what(l, m['w'])} तैयार कर रहा हूँ।",
     lambda m, l: f"ਠੀਕ ਹੈ! {m['x']} ਦੇ ਕਸਟਮਰਾਂ ਲਈ {_what(l, m['w'])} ਤਿਆਰ ਕਰ ਰਿਹਾ ਹਾਂ।"),
    (r"You have no customers yet\..*", "अभी आपके कोई कस्टमर नहीं हैं। उन्हें Customer list पेज पर जोड़िए।",
     "ਹਾਲੇ ਤੁਹਾਡੇ ਕੋਈ ਕਸਟਮਰ ਨਹੀਂ ਹਨ। ਉਹਨਾਂ ਨੂੰ Customer list ਪੇਜ 'ਤੇ ਜੋੜੋ।"),
    (r"Which customers should get it\? Your groups: (?P<g>.+?)\. Say, for example, \"send (?P<w>.+?) to (?P<f>.+?)\", "
     r"or \"send .+? to all customers\"\.(?: Your send to (?P<p>.+?) isn't finished: (?P<n>[\d,]+) still to email\. .*)?",
     lambda m, l: (f"किन कस्टमर्स को भेजूँ? आपके ग्रुप: {m['g']}। जैसे बोलिए: \"{m['f']} को भेजो\" या \"सब कस्टमर्स को भेजो\"।"
                   + (f" {m['p']} वाली सेंड अधूरी है: {m['n']} को अभी ईमेल जाना बाकी है। उसे पूरा करने के लिए \"कस्टमर्स की सेंड जारी रखो\" बोलिए।"
                      if m["p"] else "")),
     lambda m, l: (f"ਕਿਹੜੇ ਕਸਟਮਰਾਂ ਨੂੰ ਭੇਜਾਂ? ਤੁਹਾਡੇ ਗਰੁੱਪ: {m['g']}। ਜਿਵੇਂ ਬੋਲੋ: \"{m['f']} ਨੂੰ ਭੇਜੋ\" ਜਾਂ \"ਸਾਰੇ ਕਸਟਮਰਾਂ ਨੂੰ ਭੇਜੋ\"।"
                   + (f" {m['p']} ਵਾਲੀ ਸੈਂਡ ਅਧੂਰੀ ਹੈ: {m['n']} ਨੂੰ ਅਜੇ ਈਮੇਲ ਜਾਣੀ ਬਾਕੀ ਹੈ। ਉਹਨੂੰ ਪੂਰਾ ਕਰਨ ਲਈ \"ਕਸਟਮਰਾਂ ਦੀ ਸੈਂਡ ਜਾਰੀ ਰੱਖੋ\" ਬੋਲੋ।"
                      if m["p"] else ""))),
    (r"I couldn't find a customer group called (?P<x>.+?)\. Your groups: (?P<y>.+?)\.?",
     "{x} नाम का कोई कस्टमर ग्रुप नहीं मिला। आपके ग्रुप: {y}।", "{x} ਨਾਮ ਦਾ ਕੋਈ ਕਸਟਮਰ ਗਰੁੱਪ ਨਹੀਂ ਲੱਭਿਆ। ਤੁਹਾਡੇ ਗਰੁੱਪ: {y}।"),
    (r"(?P<n>[\d,]+) emails? went out today, out of your daily limit of (?P<c>[\d,]+)\.",
     "आज {n} ईमेल गए, आपकी रोज़ की सीमा {c} है।", "ਅੱਜ {n} ਈਮੇਲਾਂ ਗਈਆਂ, ਤੁਹਾਡੀ ਰੋਜ਼ ਦੀ ਹੱਦ {c} ਹੈ।"),
    (r"No send is going right now\.", "अभी कोई सेंड नहीं चल रही।", "ਹੁਣ ਕੋਈ ਸੈਂਡ ਨਹੀਂ ਚੱਲ ਰਹੀ।"),
    (r"The send to \w+ (?:is (?:going|paused)|was cut off).*", lambda m, l: _status(l, m[0]),
     lambda m, l: _status(l, m[0])),
    (r"Your carrier list has (?P<n>[\d,]+) address(?:es)? in (?P<p>[\d,]+) ports?\.",
     "आपकी कैरियर लिस्ट में {p} पोर्ट्स में {n} पते हैं।", "ਤੁਹਾਡੀ ਕੈਰੀਅਰ ਲਿਸਟ ਵਿੱਚ {p} ਪੋਰਟਾਂ ਵਿੱਚ {n} ਪਤੇ ਹਨ।"),
    (r".+ has [\d,]+ carrier address(?:es)?.*", lambda m, l: _port_counts(l, m[0]), lambda m, l: _port_counts(l, m[0])),
    (r"Here's what I found on (?P<x>[^:]+): (?P<y>.*)", "{x} पर यह मिला: {y}", "{x} 'ਤੇ ਇਹ ਮਿਲਿਆ: {y}"),
    (r"I couldn't find anything on that\..*", "इस पर कुछ नहीं मिला। दूसरे तरीके से पूछिए, या \"गूगल पर ढूंढो\" बोलिए।",
     "ਇਸ ਬਾਰੇ ਕੁਝ ਨਹੀਂ ਲੱਭਿਆ। ਹੋਰ ਤਰੀਕੇ ਨਾਲ ਪੁੱਛੋ, ਜਾਂ \"ਗੂਗਲ 'ਤੇ ਲੱਭੋ\" ਬੋਲੋ।"),
    (r"Type or say a question first\.", "पहले कोई सवाल लिखिए या बोलिए।", "ਪਹਿਲਾਂ ਕੋਈ ਸਵਾਲ ਲਿਖੋ ਜਾਂ ਬੋਲੋ।"),
    (r"That is too long for one question\. Keep it under (?P<n>\d+) letters\.",
     "एक सवाल के लिए यह बहुत लंबा है। इसे {n} अक्षरों से छोटा रखिए।", "ਇੱਕ ਸਵਾਲ ਲਈ ਇਹ ਬਹੁਤ ਲੰਮਾ ਹੈ। ਇਹਨੂੰ {n} ਅੱਖਰਾਂ ਤੋਂ ਛੋਟਾ ਰੱਖੋ।"),
    (r"That is a lot of Google searches in one minute\..*", "एक मिनट में बहुत सारी गूगल खोजें हो गईं। थोड़ा रुककर फिर पूछिए।",
     "ਇੱਕ ਮਿੰਟ ਵਿੱਚ ਬਹੁਤ ਸਾਰੀਆਂ ਗੂਗਲ ਖੋਜਾਂ ਹੋ ਗਈਆਂ। ਥੋੜ੍ਹਾ ਰੁਕ ਕੇ ਫਿਰ ਪੁੱਛੋ।"),
    (r"Okay, I'll speak Hindi now\.", "ठीक है, अब मैं हिंदी में बात करूँगा।", "ਠੀਕ ਹੈ, ਹੁਣ ਮੈਂ ਹਿੰਦੀ ਵਿੱਚ ਗੱਲ ਕਰਾਂਗਾ।"),
    (r"Okay, I'll speak Punjabi now\.", "ठीक है, अब मैं पंजाबी में बात करूँगा।", "ਠੀਕ ਹੈ, ਹੁਣ ਮੈਂ ਪੰਜਾਬੀ ਵਿੱਚ ਗੱਲ ਕਰਾਂਗਾ।"),
    # sending by voice, and the shipment details
    (r"I didn't get that command\..*",
     "मैं यह काम समझ नहीं पाया। जैसे बोलिए: \"ह्यूस्टन को रेट रिक्वेस्ट भेजो\", फिर जब मैं पूछूँ तो डिलीवरी, इक्विपमेंट वगैरह बताइए।",
     "ਮੈਂ ਇਹ ਕੰਮ ਸਮਝ ਨਹੀਂ ਸਕਿਆ। ਜਿਵੇਂ ਬੋਲੋ: \"ਹਿਊਸਟਨ ਨੂੰ ਰੇਟ ਰਿਕਵੈਸਟ ਭੇਜੋ\", ਫਿਰ ਜਦੋਂ ਮੈਂ ਪੁੱਛਾਂ ਤਾਂ ਡਿਲੀਵਰੀ, ਇਕੁਇਪਮੈਂਟ ਵਗੈਰਾ ਦੱਸੋ।"),
    (r"Okay, I stopped asking\..*", "ठीक है, मैंने पूछना बंद कर दिया। जो आपने बताया वह भर दिया है; बाकी स्क्रीन पर भर दीजिए।",
     "ਠੀਕ ਹੈ, ਮੈਂ ਪੁੱਛਣਾ ਬੰਦ ਕਰ ਦਿੱਤਾ। ਜੋ ਤੁਸੀਂ ਦੱਸਿਆ ਉਹ ਭਰ ਦਿੱਤਾ ਹੈ; ਬਾਕੀ ਸਕ੍ਰੀਨ 'ਤੇ ਭਰ ਦਿਓ।"),
    (r"I couldn't find a port or customer group called (?P<x>.+?)\. Say, for example:.*",
     "\"{x}\" नाम का कोई पोर्ट या कस्टमर ग्रुप नहीं मिला। जैसे बोलिए: \"ह्यूस्टन को रेट रिक्वेस्ट भेजो\"।",
     "\"{x}\" ਨਾਂ ਦਾ ਕੋਈ ਪੋਰਟ ਜਾਂ ਕਸਟਮਰ ਗਰੁੱਪ ਨਹੀਂ ਲੱਭਿਆ। ਜਿਵੇਂ ਬੋਲੋ: \"ਹਿਊਸਟਨ ਨੂੰ ਰੇਟ ਰਿਕਵੈਸਟ ਭੇਜੋ\"।"),
    (r"Carriers or customers\? .*",
     "कैरियर्स या कस्टमर्स? जैसे बोलिए: \"ह्यूस्टन के कैरियर्स को रेट रिक्वेस्ट भेजो\" या \"सब कस्टमर्स को कस्टमर इंट्रो भेजो\"।",
     "ਕੈਰੀਅਰਾਂ ਜਾਂ ਕਸਟਮਰਾਂ? ਜਿਵੇਂ ਬੋਲੋ: \"ਹਿਊਸਟਨ ਦੇ ਕੈਰੀਅਰਾਂ ਨੂੰ ਰੇਟ ਰਿਕਵੈਸਟ ਭੇਜੋ\" ਜਾਂ \"ਸਾਰੇ ਕਸਟਮਰਾਂ ਨੂੰ ਕਸਟਮਰ ਇੰਟਰੋ ਭੇਜੋ\"।"),
    (r"I don't know that one myself\. Say \"search it\".*",
     "यह मुझे खुद नहीं पता। \"सर्च करो\" बोलिए, मैं गूगल पर अंग्रेज़ी में ढूंढ दूँगा।",
     "ਇਹ ਮੈਨੂੰ ਆਪ ਨਹੀਂ ਪਤਾ। \"ਸਰਚ ਕਰੋ\" ਬੋਲੋ, ਮੈਂ ਗੂਗਲ 'ਤੇ ਅੰਗਰੇਜ਼ੀ ਵਿੱਚ ਲੱਭ ਦਿਆਂਗਾ।"),
    (r"Hmm, I didn't quite get that\..*",
     "हम्म, मैं ठीक से समझ नहीं पाया। आप मुझसे बात कर सकते हैं, सेंड का हाल पूछ सकते हैं, या काम बता सकते हैं, जैसे \"{ex}\"। "
     "कुछ ढूंढना हो तो \"सर्च\" और फिर शब्द बोलिए।",
     "ਹੰਮ, ਮੈਂ ਠੀਕ ਤਰ੍ਹਾਂ ਸਮਝ ਨਹੀਂ ਸਕਿਆ। ਤੁਸੀਂ ਮੇਰੇ ਨਾਲ ਗੱਲ ਕਰ ਸਕਦੇ ਹੋ, ਸੈਂਡ ਦਾ ਹਾਲ ਪੁੱਛ ਸਕਦੇ ਹੋ, ਜਾਂ ਕੰਮ ਦੱਸ ਸਕਦੇ ਹੋ, ਜਿਵੇਂ "
     "\"{ex}\"। ਕੁਝ ਲੱਭਣਾ ਹੋਵੇ ਤਾਂ \"ਸਰਚ\" ਤੇ ਫਿਰ ਸ਼ਬਦ ਬੋਲੋ।"),
]
_REPLIES = [(re.compile(p, re.S), hi, pa) for p, hi, pa in REPLIES]


def translate(text, lang):
    """One of Chomu's own English sentences in Hindi or Punjabi; anything else (a web answer) as it is."""
    if lang not in ("hi", "pa") or not text:
        return text
    for pattern, hi, pa in _REPLIES:
        m = pattern.fullmatch(text.strip())
        if not m:
            continue
        out = hi if lang == "hi" else pa
        if callable(out):
            return out(m, lang)
        parts = {k: v or "" for k, v in m.groupdict().items()}
        return out.format(**parts, ex=EXAMPLE[lang], help=HELP_TEXT[lang])
    return text


def translate_reply(reply, lang):
    reply = dict(reply)
    reply["lang"] = lang if lang in LANGS else "en"
    if reply["lang"] == "en":
        return reply
    for k in ("say", "speak"):
        if isinstance(reply.get(k), str):
            reply[k] = translate(reply[k], lang)
    return reply
