"""Rule-based classification of KUKU TV shows: language, region, Indian vs non-Indian, AI vs non-AI, genre.

Every classification also records *why* (the evidence/source column), so the numbers can be audited
and the rules tuned. Explicit app labels (language tag, 'AI' badge, genre tags) always beat heuristics.
"""

import re

# ---- language ---------------------------------------------------------------
SCRIPTS = [
    ("Tamil", 0x0B80, 0x0BFF), ("Telugu", 0x0C00, 0x0C7F), ("Kannada", 0x0C80, 0x0CFF),
    ("Malayalam", 0x0D00, 0x0D7F), ("Gujarati", 0x0A80, 0x0AFF), ("Bengali", 0x0980, 0x09FF),
    ("Punjabi", 0x0A00, 0x0A7F), ("Odia", 0x0B00, 0x0B7F), ("Devanagari", 0x0900, 0x097F),
    ("Korean", 0xAC00, 0xD7AF), ("Chinese", 0x4E00, 0x9FFF), ("Japanese", 0x3040, 0x30FF),
    ("Thai", 0x0E00, 0x0E7F), ("Arabic", 0x0600, 0x06FF),
]

MARATHI_HINTS = ["आहे", "माझ", "तुझ", "आणि", "नाही", "मराठी", "बायको", "नवरा"]
BHOJPURI_HINTS = ["भोजपुरी", "बा ", "हमार", "तोहार", "रउआ", "bhojpuri", "hamaar", "tohaar"]

HINGLISH = {
    "ka", "ki", "ke", "se", "aur", "hai", "hain", "mein", "pyaar", "pyar", "ishq", "dil", "dulhan", "dulha",
    "bahu", "saas", "beti", "beta", "patni", "pati", "shaadi", "sindoor", "mohabbat", "badla", "intezaar",
    "waaris", "gaon", "gaonwala", "bhikhari", "raja", "rani", "daayan", "shaitan", "chudail", "jayegi", "karoge",
    "yaad", "toh", "tera", "teri", "mera", "meri", "sauda", "kaisa", "kaise", "kya", "naya", "nayi", "zindagi",
    "kismat", "ghar", "maa", "babuji", "naukar", "malkin", "sautan", "devar", "bhabhi", "jija", "saali",
    "humsafar", "aashiq", "deewana", "junoon", "inteqam", "rishta", "nahi",
}
TELUGU_ROMAN = {"annayya", "amma", "nanna", "garu", "ammayi", "abbayi", "pelli", "bava", "maradalu", "kodalu"}
TAMIL_ROMAN = {"anna", "akka", "thambi", "kadhal", "ponnu", "paiyan", "veedu", "thangachi", "maapillai"}
KANNADA_ROMAN = {"mane", "huduga", "hudugi", "preethi", "magalu", "sose", "attige", "benki", "kempu"}
MALAYALAM_ROMAN = {"chechi", "chettan", "pranayam", "kalyanam", "veedu", "molu", "mon"}
SPANISH = {"el", "la", "los", "las", "con", "un", "una", "del", "mi", "su", "de", "amor", "esposa", "esposo",
           "multimillonario", "millonario", "casada", "duque", "secreto", "venganza", "corazón", "repartidor"}
PORTUGUESE = {"o", "os", "uma", "do", "da", "meu", "minha", "casamento", "bilionário", "vingança", "coração"}

LANG_ALIASES = {"bangla": "Bengali", "oriya": "Odia", "español": "Spanish", "espanol": "Spanish"}


def _script_counts(text: str) -> dict:
    counts = {}
    for ch in text:
        cp = ord(ch)
        for name, lo, hi in SCRIPTS:
            if lo <= cp <= hi:
                counts[name] = counts.get(name, 0) + 1
                break
    return counts


def _words(text: str) -> list[str]:
    return re.findall(r"[a-zA-Zñáéíóúü]+", text.lower())


def detect_language(title: str, app_language: str = "", context: str = "") -> tuple[str, str]:
    """Return (language, source). source = app_label | script | title_words | context | default."""
    if app_language:
        lang = LANG_ALIASES.get(app_language.lower(), app_language)
        return lang, "app_label"

    scripts = _script_counts(title)
    if scripts:
        top = max(scripts, key=scripts.get)
        if top == "Devanagari":
            blob = title + " " + context
            if any(h in blob for h in MARATHI_HINTS):
                return "Marathi", "script"
            if any(h.lower() in blob.lower() for h in BHOJPURI_HINTS):
                return "Bhojpuri", "script"
            return "Hindi", "script"
        return top, "script"

    words = _words(title)
    wset = set(words)
    if wset & TELUGU_ROMAN:
        return "Telugu", "title_words"
    if wset & KANNADA_ROMAN:
        return "Kannada", "title_words"
    if wset & MALAYALAM_ROMAN:
        return "Malayalam", "title_words"
    if wset & TAMIL_ROMAN:
        return "Tamil", "title_words"
    if "bhojpuri" in wset:
        return "Bhojpuri", "title_words"
    if any(w in SPANISH for w in words) and not (wset & HINGLISH) and (
        sum(w in SPANISH for w in words) >= 2 or re.search(r"[ñáéíóú]", title.lower())
            or wset & {"multimillonario", "millonario", "casada", "duque", "repartidor", "venganza"}):
        return "Spanish", "title_words"
    if wset & {"bilionário", "vingança", "casamento"}:
        return "Portuguese", "title_words"
    if wset & HINGLISH:
        return "Hindi", "title_words"

    # Section headings like "Tamil Dramas" / "Telugu Hits"
    for lang in ["Hindi", "Bhojpuri", "Gujarati", "Marathi", "Tamil", "Telugu", "Kannada", "Malayalam", "Bengali",
                 "Punjabi", "Odia", "English", "Spanish"]:
        if re.search(rf"\b{lang}\b", context, re.I):
            return lang, "context"

    if words:
        return "English", "default"
    return "Unknown", "default"


def region_for(language: str, region_map: dict) -> str:
    for region, langs in region_map.items():
        if language in langs:
            return region
    if language in ("Unknown", ""):
        return "Unknown"
    return "Other / International"


# ---- Indian vs non-Indian ---------------------------------------------------
FOREIGN_TAGS = re.compile(r"\b(dubbed|korean|k-?drama|c-?drama|chinese|japanese|international|global|hollywood|"
                          r"american|western|english original|translated)\b", re.I)
WESTERN_TROPES = re.compile(r"\b(duke|duchess|lycan|werewolf|alpha|luna|vampire|billionaire|ceo|tycoon|heiress|"
                            r"mafia don|the don|don's|bratva|cowboy|princess of|prince of|earl|marquis|"
                            r"president's|mr\.? president|my homeless billionaire)\b", re.I)
INDIAN_MARKERS = re.compile(r"\b(sindoor|mangalsutra|thakur|zamindar|sarpanch|panchayat|gaon|village|desi|"
                            r"shaadi|dulhan|bahu|saas|haveli|maharaja|raja|rani|nagin|naagin|daayan|chudail|"
                            r"mumbai|delhi|bihar|banaras|kashi|hyderabad|chennai|bengaluru|kolkata|punjab|"
                            r"sanskari|ghunghat|lehenga|mandap|pandit|guru|mahadev|krishna|ram|hanuman)\b", re.I)


def classify_origin(language: str, lang_source: str, title: str, text: str, non_indian_langs: list[str]) -> tuple[str, str, str]:
    """Return (origin, confidence, evidence)."""
    blob = f"{title} | {text}"
    m = FOREIGN_TAGS.search(blob)
    if m:
        return "Non-Indian", "high", f"tag/label '{m.group(0)}'"
    if language in non_indian_langs and language != "English":
        return "Non-Indian", "high", f"language {language}"
    if language not in ("English", "Unknown", "") and language not in non_indian_langs:
        mi = INDIAN_MARKERS.search(blob)
        mw = WESTERN_TROPES.search(title)
        if mw and not mi and lang_source != "app_label":
            return "Non-Indian", "low", f"Indian-language title but western trope '{mw.group(0)}'"
        return "Indian", "high" if lang_source in ("app_label", "script") else "medium", f"Indian language {language}"
    # English / unknown titles
    mi = INDIAN_MARKERS.search(blob)
    if mi:
        return "Indian", "medium", f"Indian marker '{mi.group(0)}'"
    mw = WESTERN_TROPES.search(blob)
    if mw:
        return "Non-Indian", "medium", f"western trope '{mw.group(0)}'"
    return "Unclear", "low", "English title, no origin signal"


# ---- AI vs non-AI -----------------------------------------------------------
AI_RE = re.compile(r"(\bAI\b|\bA\.I\.|ai[- ]generated|ai[- ]made|made with ai|ai[- ]animated|ai[- ]series|ai drama|"
                   r"generative|एआई|ஏஐ|ఏఐ|ಎಐ)", re.I)
AI_STRICT = re.compile(r"(\bAI\b|\bA\.I\.|एआई|ஏஐ|ఏఐ|ಎಐ)")  # uppercase 'AI' only for bare token


def classify_ai(badges: list[str], tags: list[str], sections: list[str], description: str) -> tuple[str, str]:
    for s in badges + tags + sections:
        if AI_STRICT.search(s) or re.search(r"ai[- ]generated|made with ai|ai[- ]animated", s, re.I):
            return "AI-generated", f"label '{s}'"
    if re.search(r"ai[- ]generated|made with ai|ai[- ]animated|generated (using|with) ai", description, re.I):
        return "AI-generated", "description mentions AI"
    return "Non-AI (not labelled AI)", "no AI label found"


# ---- genre ------------------------------------------------------------------
GENRES = [
    ("Horror / Supernatural", r"horror|ghost|daayan|dayan|chudail|shaitan|bhoot|bhoot|aatma|haunted|curse|tantrik|"
                              r"naagin|nagin|pishach|zombie|vampire|werewolf|lycan|supernatural|paranormal"),
    ("Mythology / Devotional", r"mytholog|devotional|bhakti|mahadev|shiv|krishna|\bram\b|hanuman|mahabharat|ramayan|"
                               r"\bdevi\b|\bgods?\b|goddess|parshuram"),
    ("Thriller / Crime", r"thriller|crime|murder|mystery|suspense|detective|police|cop|gangster|mafia|underworld|"
                         r"\bdon\b|killer|investigation|heist|spy"),
    ("Action", r"action|fight|warrior|soldier|army|commando|martial|kung ?fu|\bwar\b|\bhero\b"),
    ("Revenge", r"revenge|badla|inteqam|intekam|venganza|vengeance|betray"),
    ("Fantasy", r"fantasy|magic|alibaba|genie|time travel|reborn|rebirth|reincarnat|immortal|kingdom|system|god of"),
    ("Comedy", r"comedy|funny|hasya|hasi|laugh|masti|romcom|rom-com"),
    ("Family Drama", r"family|saas|bahu|beti|maa\b|parivar|devrani|jethani|sautan|joint family|in-laws|household|"
                     r"middle class"),
    ("Billionaire / CEO Romance", r"billionaire|ceo|tycoon|rich|millionaire|multimillonario|boss|heir|heiress"),
    ("Romance", r"romance|romantic|love|pyaar|pyar|ishq|mohabbat|dil\b|marriage|shaadi|wedding|dulhan|dulha|wife|"
                r"husband|bride|kadhal|preethi|pranayam|amor|casada|kiss|\bdate\b|crush|contract marriage"),
    ("Drama", r"drama|emotional|life|struggle|story"),
]


def classify_genre(tags: list[str], sections: list[str], title: str, description: str) -> tuple[str, list[str], str]:
    """Return (primary_genre, all_genres, source)."""
    def match(text):
        return [g for g, pat in GENRES if re.search(pat, text, re.I)]

    for source, texts in (("app_tags", tags), ("section", sections)):
        found = []
        for t in texts:
            for g in match(t):
                if g not in found:
                    found.append(g)
        if found:
            # prefer a specific genre over the generic 'Drama'
            primary = next((g for g in found if g != "Drama"), found[0])
            return primary, found, source
    found = match(f"{title} {description}")
    if found:
        primary = next((g for g in found if g != "Drama"), found[0])
        return primary, found, "title/description"
    return "Unclassified", [], "none"


# ---- everything -------------------------------------------------------------
def classify_show(rec: dict, cfg: dict) -> dict:
    detail = rec.get("detail") or {}
    tags = detail.get("tags", [])
    sections = rec.get("sections", [])
    badges = rec.get("badges", [])
    description = detail.get("description", "")
    context = " | ".join(sections + rec.get("tabs", []))

    language, lang_source = detect_language(rec["title"], detail.get("language", ""), context)
    region = region_for(language, cfg["region_map"])
    origin, origin_conf, origin_ev = classify_origin(
        language, lang_source, rec["title"], " | ".join(tags + sections + badges + [description]), cfg["non_indian_languages"]
    )
    ai, ai_ev = classify_ai(badges, tags, sections, description)
    primary, genres, genre_source = classify_genre(tags, sections, rec["title"], description)

    episodes = detail.get("episodes") or rec.get("card_episodes")
    return {
        "show_id": rec["show_id"],
        "title": rec["title"],
        "language": language,
        "language_source": lang_source,
        "region": region,
        "origin": origin,
        "origin_confidence": origin_conf,
        "origin_evidence": origin_ev,
        "ai_generated": ai,
        "ai_evidence": ai_ev,
        "primary_genre": primary,
        "genres": "; ".join(genres),
        "genre_source": genre_source,
        "episode_count": episodes if episodes is not None else "",
        "sections": "; ".join(sections),
        "badges": "; ".join(badges),
        "app_tags": "; ".join(tags[:20]),
        "release_dates_seen": "; ".join(detail.get("dates", [])),
        "description": description[:500],
        "source": rec.get("source", "phone_app"),
    }
