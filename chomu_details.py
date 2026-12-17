"""Shipment details said out loud, for the boxes of the Send page: "delivery Atlanta Georgia 30336, 40 high cube,
furniture, 42,000 pounds". Each value is tidied the way it is usually typed ("Atlanta, GA 30336", "40' HC",
"42,000 lbs"). Hindi and Punjabi work too ("डिलीवरी अटलांटा जॉर्जिया"); their words are spelt in English letters
for the email, so check them on the screen. Nothing here sends anything: the page fills in its own boxes."""
import difflib
import re

import chomu_lang

STATES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA", "colorado": "CO",
    "connecticut": "CT", "delaware": "DE", "florida": "FL", "georgia": "GA", "hawaii": "HI", "idaho": "ID",
    "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS", "kentucky": "KY", "louisiana": "LA",
    "maine": "ME", "maryland": "MD", "massachusetts": "MA", "michigan": "MI", "minnesota": "MN", "mississippi": "MS",
    "missouri": "MO", "montana": "MT", "nebraska": "NE", "nevada": "NV", "new hampshire": "NH", "new jersey": "NJ",
    "new mexico": "NM", "new york": "NY", "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK",
    "oregon": "OR", "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC", "south dakota": "SD",
    "tennessee": "TN", "texas": "TX", "utah": "UT", "vermont": "VT", "virginia": "VA", "washington": "WA",
    "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY", "ontario": "ON", "quebec": "QC",
}
ABBR = set(STATES.values())

# the words for each box, besides its own name ("ready date" for ready_date); Hindi and Punjabi in Hindi letters
LABELS = {
    "delivery": ("delivery address", "delivery location", "delivery", "delivering to", "deliver to", "delivers to",
                 "deliver", "destination", "drop off", "drop", "consignee", "डिलीवरी", "डिलिवरी", "डलिवरी", "डलीवरी",
                 "डिलीवर", "डेस्टिनेशन", "पहुंचाना", "पहुंचानी"),
    "equipment": ("equipment type", "equipment", "container type", "container size", "trailer", "इक्विपमेंट",
                  "इकविपमेंट", "इक्विपमैंट", "इकुइपमेंट", "इक्यूपमेंट", "उपकरण"),
    "commodity": ("commodity", "product", "goods", "cargo", "freight", "item", "कमोडिटी", "कमोडटी", "कमोडीटी", "माल",
                  "सामान", "समान"),
    "weight": ("weight", "weighs", "वेट", "वेट्ट", "वैट", "वजन", "भार"),
    "shipment_type": ("shipment type", "type of shipment", "load type", "type", "शिपमेंट टाइप", "शिपमैंट टाइप",
                      "टाइप", "किस्म"),
    "containers": ("number of containers", "how many containers", "containers", "कंटेनर्स", "कंटेनरां", "कितने कंटेनर"),
    "ready_date": ("ready date", "ready on", "ready", "available", "रेडी डेट", "रेडी", "तैयार"),
    "pickup_date": ("pickup date", "pick up date", "pick-up date", "pickup", "pick up", "पिकअप डेट", "पिकअप", "पिक अप"),
    "reply_by": ("reply by", "answer by", "rates by", "रिप्लाई बाय", "जवाब"),
    "notes": ("notes", "note", "remarks", "comment", "नोट्स", "नोट", "टिप्पणी"),
}
SHIPMENT_TYPES = ("legal weight", "overweight", "hazmat", "reefer", "transload", "import", "export", "drayage",
                  "ftl", "ltl", "flatbed")
TYPE_WORDS = {"इंपोर्ट": "Import", "इम्पोर्ट": "Import", "इमपोर्ट": "Import", "एक्सपोर्ट": "Export", "एकसपोर्ट": "Export",
              "हैज़मैट": "Hazmat", "हैजमैट": "Hazmat", "हेजमेट": "Hazmat", "रीफर": "Reefer", "रीफ़र": "Reefer",
              "ओवरवेट": "Overweight", "ट्रांसलोड": "Transload",
              # Punjabi spellings, in Hindi letters (Punjabi writes no half letters: ਇੰਪੋਰਟ -> इंपोरट)
              "इंपोरट": "Import", "ऐकसपोरट": "Export", "एकसपोरट": "Export", "टरांसलोड": "Transload",
              "लीगल वेट": "Legal Weight", "डरेएज": "Drayage", "ड्रेएज": "Drayage", "ड्रेयेज": "Drayage"}
NUMBER_WORDS = {"बीस": "20", "चालीस": "40", "चालिस": "40", "पैंतालीस": "45", "पैंतालिस": "45", "तिरेपन": "53",
                "तरेपन": "53", "ਵੀਹ": "20", "ਚਾਲੀ": "40", "ਪੰਜਤਾਲੀ": "45", "twenty": "20", "forty": "40",
                "forty five": "45", "forty-five": "45", "fifty three": "53", "fifty-three": "53"}
WEIGHT_RE = re.compile(r"\d[\d,.]*\s*(?:thousand\s*)?(?:lbs?|pounds?|kgs?|kilos?|tons?|tonnes?|पाउंड|किलो|टन)", re.I)
EQUIPMENT_RE = re.compile(r"\b(?:20|40|45|53)\s*(?:'|ft|feet|foot)?\s*(?:hc|hq|high\s*cube|std|standard|reefer|flat\s*rack|open\s*top|dry\s*van)\b",
                          re.I)
THOUSAND_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(?:thousand|k|हजार|हज़ार|ਹਜ਼ਾਰ|ਹਜਾਰ)\b", re.I)

SPLIT = r",(?!\d{3}\b)|\band\b|और|ਅਤੇ|\bthen\b"
_ALL_LABELS = sorted(((w, f) for f, ws in LABELS.items() for w in ws), key=lambda x: -len(x[0]))


def _norm(text):
    text = chomu_lang.gurmukhi_to_devanagari(str(text or ""))
    text = re.sub("[०-९]", lambda m: str(ord(m.group(0)) - 0x966), text)
    return " ".join(text.replace("’", "'").split())


def _bound(word):
    return rf"(?<![\w{chomu_lang.DEVA}]){re.escape(word)}(?![\w{chomu_lang.DEVA}])"


# English words often said in Hindi letters in a shipment: matched by sound, so they are spelt right in the email
KNOWN_WORDS = (
    "Atlanta", "Dallas", "Houston", "Chicago", "Memphis", "Nashville", "Charlotte", "Savannah", "Charleston", "Miami",
    "Orlando", "Tampa", "Jacksonville", "Laredo", "El Paso", "San Antonio", "Austin", "Phoenix", "Denver", "Seattle",
    "Portland", "Oakland", "Los Angeles", "Long Beach", "San Diego", "Las Vegas", "Salt Lake City", "Kansas City",
    "St. Louis", "Indianapolis", "Columbus", "Cincinnati", "Cleveland", "Detroit", "Pittsburgh", "Philadelphia",
    "Baltimore", "Newark", "New York", "Boston", "Norfolk", "Richmond", "Raleigh", "Greensboro", "Birmingham",
    "New Orleans", "Mobile", "Louisville", "Minneapolis", "Milwaukee", "Omaha", "Oklahoma City", "Tulsa",
    "Albuquerque", "Fort Worth", "Toronto", "Montreal", "Edison", "Elizabeth", "Joliet", "Fontana", "Ontario",
    "Riverside", "Stockton", "Tacoma",
    "Furniture", "Steel", "Paper", "Plastic", "Plastics", "Textiles", "Clothing", "Electronics", "Auto parts", "Machinery",
    "Food", "Frozen food", "Tires", "Chemicals", "Toys", "Shoes", "Beverages", "Drinks", "Lumber", "Wood", "Scrap",
    "Coffee", "Rice", "Grain", "Cotton", "Glass", "Tiles", "Cement", "Fertilizer", "Batteries", "Solar panels",
    "Appliances", "Household goods", "General cargo", "Fruits", "Vegetables", "Meat", "Seafood", "Candy",
    "Cosmetics", "Medicine", "Pipes", "Aluminum", "Copper", "Rubber", "Resin", "Cardboard", "Pallets",
    "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "Today", "Tomorrow", "ASAP")
# said often, and not always matched by sound
HINDI_WORDS = {"स्टील": "Steel", "पेपर": "Paper", "फूड": "Food", "ग्लास": "Glass", "टायर": "Tires", "वुड": "Wood",
               "राइस": "Rice", "चावल": "Rice", "कपड़े": "Clothing", "कपड़ा": "Textiles", "खिलौने": "Toys", "जूते": "Shoes",
               "लकड़ी": "Wood", "शिकागो": "Chicago", "लॉस एंजेलेस": "Los Angeles", "लॉस एंजिल्स": "Los Angeles",
               "लॉस": "Los", "एंजेलेस": "Angeles", "एंजिल्स": "Angeles", "न्यूयॉर्क": "New York", "न्यू": "New",
               "यॉर्क": "York", "सोमवार": "Monday", "मंगलवार": "Tuesday", "बुधवार": "Wednesday", "गुरुवार": "Thursday",
               "वीरवार": "Thursday", "शुक्रवार": "Friday", "शनिवार": "Saturday", "रविवार": "Sunday", "एतवार": "Sunday",
               "आज": "Today", "कल": "Tomorrow", "परसों": "Day after tomorrow", "जल्दी": "ASAP"}
_L = chomu_lang._letters
HINDI_WORDS = {_L(k): v for k, v in HINDI_WORDS.items()}
NUMBER_WORDS = {_L(k): v for k, v in NUMBER_WORDS.items()}
_CONS_SET = set(chomu_lang._CONS)


def _spell(word):
    """One word in Hindi letters, spelt in English by sound, the silent "a" left out: "अटलांटा" -> "atlanta"."""
    w = chomu_lang._letters(word)
    syl = []  # [consonants, vowel] pieces
    i = 0
    while i < len(w):
        c = w[i]
        nxt = w[i + 1] if i + 1 < len(w) else ""
        if c in _CONS_SET:
            if nxt in chomu_lang._SIGNS:
                syl.append([chomu_lang._CONS[c], chomu_lang._SIGNS[nxt]])
                i += 2
                continue
            if nxt == "्":
                syl.append([chomu_lang._CONS[c], ""])
                i += 2
                continue
            syl.append([chomu_lang._CONS[c], "a*" if nxt else ""])  # the "a" each letter carries; none at the end
        elif c in chomu_lang._VOWELS:
            syl.append(["", chomu_lang._VOWELS[c]])
        elif c == "ं" and syl:
            syl[-1][1] = syl[-1][1].replace("a*", "a") + "n"
        elif "०" <= c <= "९":
            syl.append([str(ord(c) - 0x966), ""])
        else:
            syl.append([c, ""])
        i += 1
    # the carried "a" is silent between a vowel and a consonant with its own vowel: "a-ṭa-laa" -> "aṭ-laa"
    for k, (cons, vow) in enumerate(syl):
        if vow == "a*":
            before = k > 0 and syl[k - 1][1] not in ("", "a*")
            after = k + 1 < len(syl) and syl[k + 1][0] and syl[k + 1][1] not in ("", "a*")
            syl[k][1] = "" if before and after else "a"
    s = "".join(c + v for c, v in syl)
    for a, b in (("aa", "a"), ("ee", "i"), ("oo", "u"), ("chh", "ch"), ("aai", "ai")):
        s = s.replace(a, b)
    return s


def english_letters(text):
    """Hindi letters in English, for an email: known freight words and cities as they are spelt ("फर्नीचर" ->
    "Furniture"), other words by sound."""
    words = [_L(w) if chomu_lang.has_indic(w) else w for w in str(text).split()]
    out, i = [], 0
    while i < len(words):
        w = words[i]
        if not chomu_lang.has_indic(w):
            out.append(w)
            i += 1
            continue
        if w in NUMBER_WORDS or w in HINDI_WORDS:
            two = " ".join(words[i:i + 2])
            if two in HINDI_WORDS:
                out.append(HINDI_WORDS[two])
                i += 2
                continue
            out.append(NUMBER_WORDS.get(w) or HINDI_WORDS[w])
            i += 1
            continue
        run = []  # the Hindi words in a row from here, matched to a known word as a whole ("लॉस एंजेलेस")
        j = i
        while j < len(words) and chomu_lang.has_indic(words[j]) and words[j] not in NUMBER_WORDS and len(run) < 3:
            run.append(words[j])
            j += 1
        name, span = chomu_lang.best_name(run, KNOWN_WORDS, cutoff=0.72)
        if name and span[0] == 0:
            out.append(name)
            i += span[1]
            continue
        out.append(_spell(w))
        i += 1
    return " ".join(out)


STATES_HI = {"जॉर्जिया": "GA", "जार्जिया": "GA", "जारजीआ": "GA", "टेक्सास": "TX", "टैक्सस": "TX", "टेक्सस": "TX",
             "कैलिफोर्निया": "CA", "कैलिफ़ोर्निया": "CA", "कैलीफोर्निया": "CA", "फ्लोरिडा": "FL", "फलोरिडा": "FL",
             "इलिनॉय": "IL", "इलिनोइस": "IL", "न्यू जर्सी": "NJ", "न्यूजर्सी": "NJ", "न्यू यॉर्क": "NY", "न्यूयॉर्क": "NY",
             "ओहायो": "OH", "ओहियो": "OH", "टेनेसी": "TN", "नॉर्थ कैरोलिना": "NC", "साउथ कैरोलिना": "SC",
             "वर्जीनिया": "VA", "वर्जिनिया": "VA", "पेंसिल्वेनिया": "PA", "एरिज़ोना": "AZ", "एरिजोना": "AZ",
             "मिशिगन": "MI", "इंडियाना": "IN", "केंटकी": "KY", "अलबामा": "AL", "लुइसियाना": "LA", "लूसियाना": "LA",
             "मिसौरी": "MO", "वाशिंगटन": "WA", "ओरेगन": "OR", "नेवादा": "NV", "यूटा": "UT", "कोलोराडो": "CO",
             "मिसिसिपी": "MS", "अर्कांसस": "AR", "ओक्लाहोमा": "OK", "कंसास": "KS", "नेब्रास्का": "NE", "आयोवा": "IA",
             "मिनेसोटा": "MN", "विस्कॉन्सिन": "WI", "मैरीलैंड": "MD", "मैसाचुसेट्स": "MA", "कनेक्टिकट": "CT"}
STATES_HI = {chomu_lang._letters(k): v for k, v in STATES_HI.items()}
COMMON = {"in", "or", "me", "ok", "hi", "oh", "de", "id", "al", "ma", "pa", "co", "la", "ne", "on"}


def _state(words):
    """(where the state is in words, its two letters, how many words it takes), for the last state said."""
    low = [chomu_lang._letters(w).strip(",.") if chomu_lang.has_indic(w) else w.lower().strip(",.") for w in words]
    for i in range(len(low) - 1, -1, -1):
        for n in (2, 1):
            name = " ".join(low[i:i + n])
            if len(low[i:i + n]) == n and (name in STATES or name in STATES_HI):
                return i, STATES.get(name) or STATES_HI[name], n
        raw = words[i].strip(",.")
        if raw.upper() in ABBR and (raw.isupper() or low[i] not in COMMON) and \
                (i == len(low) - 1 or low[i + 1][:1].isdigit() or raw.isupper()):
            return i, raw.upper(), 1
    if any(chomu_lang.has_indic(w) for w in words):  # "जारजीया": by sound
        name, span = chomu_lang.best_name(words, list(STATES_HI), cutoff=0.7)
        if name:
            return span[0], STATES_HI[name], span[1] - span[0]
    return None


def tidy(field, value):
    """A value as it is usually typed in that box."""
    v = _norm(value).strip(" ,.;:-")
    for _ in range(2):
        v = re.sub(r"^(?:is|are|it's|it is|=|to|at|in|into|will be|would be|की|का|के|है|हैं|ਦੀ|ਦਾ|ਹੈ|में|ਵਿੱਚ)\s+", "", v,
                   flags=re.I)
    v = re.sub(r"\s+(?:है|हैं|ਹੈ|ਹਨ|please)$", "", v, flags=re.I).strip(" ,.;:-")
    if not v:
        return ""
    if field == "equipment":
        return _equipment(v)
    if field == "weight":
        return _weight(v)
    if field == "shipment_type":
        for w, t in TYPE_WORDS.items():
            if w in v:
                return t
        v = english_letters(v)
        if chomu_lang.has_indic(value):  # spelled out from Hindi or Punjabi letters ("inporat"): the type it sounds like
            near = difflib.get_close_matches(v.lower(), SHIPMENT_TYPES, n=1, cutoff=0.75)
            v = near[0] if near else v
        return " ".join(x.capitalize() if x.lower() not in ("ftl", "ltl") else x.upper() for x in v.split())
    if field == "delivery" or field.endswith(("_location", "_address", "_city")):
        return _place(v)
    v = english_letters(v)
    return v[0].upper() + v[1:]


def _place(v):
    """ "atlanta georgia 30336" -> "Atlanta, GA 30336" (Hindi letters too)."""
    words = v.replace(",", " ").split()
    zip_ = next((w for w in reversed(words) if re.fullmatch(r"\d{5}(?:-\d{4})?", w)), "")
    rest = [w for w in words if w != zip_]
    st = _state(rest)
    if st:
        i, abbr, n = st
        rest = rest[:i] + rest[i + n:]
    city = " ".join(w if w.isupper() and len(w) <= 3 else w.capitalize() for w in english_letters(" ".join(rest)).split())
    if not st:
        return f"{city} {zip_}".strip()
    return f"{city}, {abbr} {zip_}".strip() if city else f"{abbr} {zip_}".strip()


def _equipment(v):
    low = english_letters(v).lower()
    for w, n in NUMBER_WORDS.items():
        low = re.sub(_bound(w.lower()), n, low)
    low = low.replace("फुट", "ft").replace("फीट", "ft").replace("हाई क्यूब", "hc").replace("हाई क्यूब", "hc")
    m = re.search(r"\b(20|40|45|48|53)\s*(?:'|ft|feet|foot|footer|-foot)?\s*(.*)$", low)
    size, kind = (m.group(1), m.group(2)) if m else ("", low)
    kinds = (("hc", r"\b(?:hc|hq|high\s*-?\s*cube|haai?\s*kyub|hai kyub)\b"), ("Reefer", r"reefer|refrigerated|rifar|reefar"),
             ("Flat rack", r"flat\s*-?rack|flat"), ("Open top", r"open\s*-?top"), ("Dry van", r"dry\s*van|van\b"),
             ("STD", r"\b(?:std|standard|dry|regular|normal|gp|general)\b"))
    name = next((k for k, pat in kinds if re.search(pat, kind)), "")
    if size and name:
        return f"{size}' {'HC' if name == 'hc' else name}"
    if size and not kind.strip():
        return f"{size}'"
    if name:
        return "HC" if name == "hc" else name
    return v[0].upper() + v[1:]


def _weight(v):
    low = english_letters(v).lower().replace(",", "")
    low = THOUSAND_RE.sub(lambda m: str(int(float(m.group(1)) * 1000)), low)
    m = re.search(r"(\d+(?:\.\d+)?)\s*(lbs?|pounds?|पाउंड|पौंड|ਪੌਂਡ|kgs?|kilos?|kilograms?|किलो|tons?|tonnes?|टन)?", low)
    if not m:
        return v
    n = float(m.group(1))
    unit = m.group(2) or ""
    unit = ("kg" if unit.startswith(("kg", "kilo", "किलो")) else "tons" if unit.startswith(("ton", "टन"))
            else "lbs")
    num = f"{int(n):,}" if n == int(n) else f"{n:,}"
    return f"{num} {unit}"


def _guess(part):
    """A detail said without its name, by how it looks: "40 high cube", "42,000 pounds", "import"."""
    raw = _norm(part)
    low = (english_letters(raw) + " | " + raw).lower()
    if re.search(r"\b\d[\d,.]*\s*(?:thousand\s*)?(?:lbs?|pounds?|kgs?|kilos?|tons?|tonnes?)\b|पाउंड|किलो|\bटन\b", low):
        return "weight"
    if re.search(r"\b(?:20|40|45|53)\s*(?:'|ft|feet|foot)?\s*(?:hc|hq|high\s*cube|std|standard|reefer|flat|open|dry)\b"
                 r"|हाई क्यूब|high cube|reefer|flat rack|open top|dry van", low):
        return "equipment"
    if any(re.search(_bound(t), low) for t in SHIPMENT_TYPES) or any(w in part for w in TYPE_WORDS):
        return "shipment_type"
    if re.search(r"\b\d{5}\b", low) or _state(low.split()):
        return "delivery"
    return None


def parse(text, fields=None):
    """{box name: tidied value} for the details named in text. fields: the boxes there are (names), or None for
    all the usual ones. Parts said without a name are placed by how they look ("40 high cube" is equipment)."""
    return _parse(text, fields)[0]


def _parse(text, fields=None):
    s = _norm(text)
    allowed = set(fields) if fields else set(LABELS)
    labels = [(w, f) for w, f in _ALL_LABELS if f in allowed]
    for f in allowed:  # a template's own boxes: "rate per mile" for {rate_per_mile}
        own = f.replace("_", " ")
        if own not in dict(labels):
            labels.append((own, f))
    labels.sort(key=lambda x: -len(x[0]))
    hits, taken = [], []
    for word, f in labels:
        for m in re.finditer(_bound(word), s, flags=re.I):
            if any(a < m.end() and m.start() < b for a, b in taken):
                continue
            if word == "type" and f == "shipment_type" and not re.search(r"(?:shipment|load)\s*$|^\W*type\b", s[:m.start()] + " ", re.I) \
                    and m.start() > 0:
                continue  # "type" alone only at the start ("type import")
            if word in ("ready", "drop", "deliver", "freight", "item", "trailer", "available", "note") and \
                    re.match(r"\s*$", s[m.end():]):
                continue
            hits.append((m.start(), m.end(), f))
            taken.append((m.start(), m.end()))
    hits.sort()
    values = {}
    head = s[:hits[0][0]] if hits else s
    for i, (a, b, f) in enumerate(hits):
        end = hits[i + 1][0] if i + 1 < len(hits) else len(s)
        raw = re.sub(r"(?:,|\band\b|और|ਅਤੇ|ते)\s*$", "", s[b:end].strip(), flags=re.I).strip()
        if f in values or not raw:
            continue
        # "delivery Atlanta GA 30336, 40 high cube": what follows a comma may be another detail of its own
        first, *more = [p.strip() for p in re.split(SPLIT, raw) if p.strip()] or [raw]
        keep = [first]
        for p in more:
            g = _guess(p)
            if g and g != f and g in allowed and g not in values:
                values[g] = tidy(g, p)
            elif f not in ("notes", "commodity") and "commodity" in allowed and "commodity" not in values \
                    and not _state(p.split()) and not re.search(r"\d", p):
                values["commodity"] = tidy("commodity", p)
            else:
                keep.append(p)
        values[f] = tidy(f, ", ".join(keep) if f in ("delivery", "notes", "commodity") else " ".join(keep))
    if hits:
        parts = [p.strip() for p in re.split(SPLIT, head) if p.strip()]
    else:
        parts = [p.strip() for p in re.split(SPLIT, s) if p.strip()]
    for p in parts:
        g = _guess(p)
        if g and g in allowed and g not in values:
            values[g] = tidy(g, p)
    return {k: v for k, v in values.items() if v}, bool(hits)


def said_alone(text, field, fields=None):
    """The answer to "What's the delivery?": the whole sentence is that box's value, unless it names boxes."""
    found, named = _parse(text, fields)
    if named:
        return found
    if found and field in found:
        return found
    out, rest = {}, _norm(text)
    allowed = set(fields) if fields else set(LABELS)
    for g, pat in (("weight", WEIGHT_RE), ("equipment", EQUIPMENT_RE)):
        m = pat.search(rest)
        if g != field and g in allowed and m and rest[:m.start()].strip():
            out[g] = tidy(g, m.group(0))
            rest = (rest[:m.start()] + " " + rest[m.end():]).strip(" ,")
    v = tidy(field, rest)
    if v:
        out[field] = v
    return out
