"""kukutv.app website source.

The sitemaps (which robots.txt allows) list every show with a last-modified date. Each show page embeds the
show's data: language, genre, tropes, the AI-content warning, Indian-context score, IP source, publish date,
episode and view counts. Fetching show pages goes against the site's robots.txt for generic crawlers, so it
is rate-limited and capped (see --limit / --delay).

Cast/crew/creator names and emails on the page are deliberately NOT collected.
"""

import json
import re
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET

BASE = "https://kukutv.app"
SITEMAP_INDEX = f"{BASE}/sitemap.xml"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
NS = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}

LANG_NAMES = {
    "hindi": "Hindi", "bhojpuri": "Bhojpuri", "gujarati": "Gujarati", "marathi": "Marathi", "punjabi": "Punjabi",
    "haryanvi": "Haryanvi", "rajasthani": "Rajasthani", "tamil": "Tamil", "telugu": "Telugu", "kannada": "Kannada",
    "malayalam": "Malayalam", "bengali": "Bengali", "bangla": "Bengali", "odia": "Odia", "assamese": "Assamese",
    "english": "English", "spanish": "Spanish", "portuguese": "Portuguese",
    "hi": "Hindi", "bn": "Bengali", "te": "Telugu", "ta": "Tamil", "ml": "Malayalam", "kn": "Kannada", "en": "English",
    "mr": "Marathi", "gu": "Gujarati", "bho": "Bhojpuri", "pa": "Punjabi", "or": "Odia", "es": "Spanish",
}


class RateLimited(Exception):
    """kukutv.app answered 'Too Many Requests' (it redirects to /error?code=429 instead of sending a 429)."""


def _is_rate_limited(final_url: str, page: str = "") -> bool:
    u = final_url or ""
    return "code=429" in u or "TOO_MANY_REQUESTS" in u or ("/error" in u and "Too+Many" in u)


def _get(url: str, timeout=60, retries=3, check_rate_limit=False) -> str:
    last = None
    for attempt in range(retries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Language": "en-IN,en;q=0.9"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                page = r.read().decode("utf-8", "replace")
                if check_rate_limit and _is_rate_limited(r.geturl(), page):
                    raise RateLimited(url)
                return page
        except urllib.error.HTTPError as e:
            if e.code == 429 and check_rate_limit:
                raise RateLimited(url)
            if e.code == 404:
                raise
            last = e
        except (urllib.error.URLError, TimeoutError) as e:
            last = e
        time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"GET {url} failed: {last}")


# ---- sitemaps (allowed by robots.txt) -----------------------------------------
def list_shows(index_url: str = SITEMAP_INDEX, marker: str = "/show/", url_fn=None) -> list[dict]:
    """Every show URL in the sitemaps, with its lastmod date."""
    index = ET.fromstring(_get(index_url))
    maps = [loc.text.strip() for loc in index.findall(".//sm:sitemap/sm:loc", NS)]
    shows, seen = [], set()
    for sm in maps:
        if "content" not in sm:
            continue
        root = ET.fromstring(_get(sm))
        for url in root.findall("sm:url", NS):
            loc = url.findtext("sm:loc", default="", namespaces=NS).strip()
            if marker not in loc:
                continue
            slug = loc.rstrip("/").rsplit("/", 1)[-1]
            if slug in seen:
                continue
            seen.add(slug)
            shows.append({"slug": slug, "url": url_fn(slug) if url_fn else loc, "sitemap_lastmod": url.findtext("sm:lastmod", default="", namespaces=NS)})
    return shows


# ---- show page ----------------------------------------------------------------
_PUSH_RE = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)', re.S)
_LD_RE = re.compile(r'<script type="application/ld\+json"[^>]*>(.*?)</script>', re.S)


def _flight_text(page: str) -> str:
    parts = []
    for lit in _PUSH_RE.findall(page):
        try:
            parts.append(json.loads(lit))
        except json.JSONDecodeError:
            continue
    return "".join(parts)


def _json_object_at(text: str, start: int):
    depth, in_str, esc = 0, False, False
    for j in range(start, len(text)):
        ch = text[j]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start:j + 1])
    return None


def _show_object(flight: str, slug: str) -> dict | None:
    for m in re.finditer(r'"show":\{"id":"?\d+"?,"slug":"' + re.escape(slug) + '"', flight):
        try:
            obj = _json_object_at(flight, m.start() + len('"show":'))
            if obj:
                return obj
        except json.JSONDecodeError:
            continue
    return None


def _tvseries(page: str) -> dict:
    for raw in _LD_RE.findall(page):
        try:
            d = json.loads(raw)
        except json.JSONDecodeError:
            continue
        for it in d.get("@graph", [d]) if isinstance(d, dict) else []:
            if isinstance(it, dict) and it.get("@type") in ("TVSeries", "Movie", "CreativeWorkSeries"):
                return it
    return {}


def _lang(code: str) -> str:
    return LANG_NAMES.get((code or "").lower().strip(), (code or "").title())


def _genre_name(genre: dict) -> str:
    """English genre name; Storizz shows genre titles in Hindi, so fall back to the English slug."""
    title = (genre.get("title") or "").strip()
    if title and title.isascii():
        return title
    slug = (genre.get("slug") or "").strip("_- ")
    return slug.replace("-", " ").replace("_", " ").title() if slug else title


def parse_show_page(page: str, slug: str) -> dict:
    if re.search(r"<title>\s*Show Not Found", page, re.I):
        return {"page_status": "not_found", "parsed_from": "none"}
    ld = _tvseries(page)
    show = _show_object(_flight_text(page), slug) or {}
    meta = show.get("metaData") or {}
    genre = show.get("genre") or {}
    if isinstance(genre, str):  # freedrama.app gives the genre as plain text
        genre = {"title": genre}
    ctype = show.get("contentType") or {}
    lang_obj = show.get("lang") or {}
    country = (ld.get("countryOfOrigin") or {}).get("name", "") if isinstance(ld.get("countryOfOrigin"), dict) else ""
    ld_genres = ld.get("genre") or []
    if isinstance(ld_genres, str):
        ld_genres = [ld_genres]
    language = _lang(show.get("language") or lang_obj.get("titleSecondary") or ld.get("inLanguage", ""))
    alt = show.get("alternateLanguages") or []
    return {
        "kuku_id": show.get("id", ""),
        "title": show.get("title") or ld.get("name", ""),
        "language": language,
        "language_label": show.get("languageLabel", ""),
        "alternate_languages": "; ".join(_lang(a.get("slug") or a.get("title", "")) if isinstance(a, dict) else str(a) for a in alt),
        "genre": _genre_name(genre) or (ld_genres[0] if ld_genres else ""),
        "tropes": "; ".join(show.get("tropes") or []),
        "ai_warning": show.get("aiWarning") or "",
        "indian_context": meta.get("indianContext", ""),
        "ip_source": meta.get("ipSource", ""),
        "vo_type": meta.get("voType") or ("dubbed" if isinstance(show.get("credits"), dict) and show["credits"].get("dubbingStudios") else ""),
        "country_of_origin": country,
        "content_type": ctype.get("title", ""),
        "show_type": show.get("showType", ""),
        "status": show.get("status", ""),
        "completion": show.get("completionStatusLabel", ""),
        "episodes": show.get("nEpisodes") or show.get("totalEpisodes") or show.get("episodeCount") or ld.get("numberOfEpisodes", ""),
        "views": show.get("nListens") or (ld.get("interactionStatistic") or {}).get("userInteractionCount", ""),
        "duration_hours": round(show["durationS"] / 3600, 1) if show.get("durationS") else "",
        "is_premium": show.get("isPremium", ""),
        "monetization": show.get("monetizationType", ""),
        "content_rating": ld.get("contentRating", ""),
        "labels": "; ".join(dict.fromkeys(l for l in (show.get("labels") or [])
                                          if isinstance(l, str) and len(l) < 40 and "/" not in l and re.search(r"[A-Za-z]{2}", l))),
        "published_on": (show.get("publishedOn") or ld.get("datePublished") or "")[:10],
        "created_on": (show.get("createdOn") or "")[:10],
        "updated_at": (show.get("updatedAt") or "")[:10],
        "synopsis": (show.get("descriptionSecondary") or ld.get("description") or "")[:300],
        "parsed_from": "page_data" if show else ("json_ld" if ld else "none"),
        "page_status": "ok" if (show or ld) else "unparsed",
    }


def fetch_show(entry: dict) -> dict:
    try:
        page = _get(entry["url"], check_rate_limit=True)
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        page = "<title>Show Not Found</title>"
    rec = parse_show_page(page, entry["slug"])
    rec.update({"slug": entry["slug"], "url": entry["url"], "sitemap_lastmod": entry.get("sitemap_lastmod", "")})
    return rec


# ---- classification -----------------------------------------------------------



_CHINESE = re.compile(r"\b(Zhong|Bai|Li|Wang|Zhang|Chen|Lin|Liu|Yang|Huang|Zhao|Wu|Zhou|Xu|Sun|Zhu|Hu|Guo|Gao|Luo|"
                      r"Xiao|Qin|Shen|Ye|Gu|Su|Jiang|Han|Tang|Song|Xia|Mo|Fu|Qiao|Jiang|Lu|Feng|Yun|Ling|Xue|"
                      r"Ming|Wei|Jun|Hao|Yan|Xin|Yu|Long|Tian|Kim|Park|Lee|Choi|Jung|Kang|Yoon)\b")
_WESTERN = re.compile(r"\b(George|Catherine|James|John|Michael|David|William|Robert|Richard|Charles|Thomas|Daniel|"
                      r"Matthew|Andrew|Henry|Edward|Alexander|Sebastian|Lucas|Ethan|Liam|Noah|Oliver|Jack|Ryan|"
                      r"Emma|Olivia|Sophia|Isabella|Emily|Grace|Chloe|Lily|Mia|Ava|Charlotte|Amelia|Elizabeth|"
                      r"Victoria|Rose|Anna|Sarah|Jessica|Rachel|Laura|Julia|Hannah|Natalie|Vivian|Ivy|Stella|"
                      r"Luna|Elena|Claire|Diana|Helen|Lucy|Alice|Kate|Nina|Jasper|Adrian|Damian|Vincent)\b")
_INDIAN = re.compile(r"\b(Raj|Rahul|Rohan|Arjun|Vikram|Aditya|Karan|Kabir|Aryan|Ravi|Suresh|Ramesh|Mahesh|Shiva|"
                     r"Krishna|Ram|Shyam|Mohan|Vijay|Ajay|Sanjay|Amit|Ankit|Abhay|Dev|Veer|Yash|Kunal|Nikhil|"
                     r"Priya|Meera|Anjali|Kavya|Ananya|Pooja|Neha|Riya|Radha|Lakshmi|Sita|Gauri|Parvati|Durga|"
                     r"Shreya|Divya|Sneha|Nandini|Tara|Isha|Simran|Kiran|Aarti|Kajal|Rani|Raja|Thakur|"
                     r"Kumar|Singh|Sharma|Verma|Gupta|Reddy|Rao|Nair|Iyer|Pillai|Menon|Das|Khan|Malhotra|"
                     r"Kapoor|Mehra|Chauhan|Rathore|Agarwal|Patel|Shah|Joshi|Mishra|Pandey|Tiwari|Yadav|"
                     r"Chaudhary|Banerjee|Chatterjee|Mukherjee|Bose|Sen|Ghosh|Murthy|Naidu|Gowda|"
                     r"sindoor|mangalsutra|haveli|panchayat|village|Mumbai|Delhi|Kolkata|Chennai|Hyderabad)\b")


def origin_from_names(title: str, synopsis: str) -> tuple[str, str]:
    """Indian vs non-Indian from the names/places in the English synopsis (used where the site gives no score)."""
    blob = f"{title} {synopsis}"
    ind = _INDIAN.findall(blob)
    fgn = _CHINESE.findall(blob) + _WESTERN.findall(blob)
    if not ind and not fgn:
        return "Unclear", "heuristic: no names in synopsis"
    if len(ind) > len(fgn):
        return "Indian", f"heuristic: Indian names ({', '.join(sorted(set(ind))[:3])})"
    if len(fgn) > len(ind):
        return "Non-Indian", f"heuristic: foreign names ({', '.join(sorted(set(fgn))[:3])})"
    return "Mixed / adapted", "heuristic: mixed names"


def classify(rec: dict, region_map: dict) -> dict:
    lang = rec.get("language") or "Unknown"
    region = next((r for r, langs in region_map.items() if lang in langs), "Other / International" if lang != "Unknown" else "Unknown")

    ic = str(rec.get("indian_context", "")).strip()
    try:
        ic_val = float(ic) if ic else None
    except ValueError:
        ic_val = None
    country = (rec.get("country_of_origin") or "").upper()
    ip = rec.get("ip_source") or ""
    # indianContext (0-100) is the site's own score of how Indian a story is. countryOfOrigin is always 'IN'
    # (it's the publisher), and ipSource only says original vs acquired, so neither decides origin on its own.
    if country and country not in ("IN", "INDIA"):
        origin, why = "Non-Indian", f"countryOfOrigin={country}"
    elif ic_val is None or (not ip and ic_val == 0):
        origin, why = "Unclear", "indianContext missing" if ic_val is None else "metadata incomplete (indianContext=0, no ipSource)"
    elif ic_val >= 60:
        origin, why = "Indian", f"indianContext={ic}"
    elif ic_val <= 40:
        origin, why = "Non-Indian", f"indianContext={ic}"
    else:
        origin, why = "Mixed / adapted", f"indianContext={ic}"

    ip_type = {"original": "Original", "acquired_paid": "Acquired (licensed)"}.get(ip, ip.replace("_", " ").title() or "Unknown")
    if ic_val is None and country in ("", "IN", "INDIA") and not ip:
        # sites without KUKU's Indian-context score (Storizz): judge by the character names in the synopsis
        origin, why = origin_from_names(rec.get("title", ""), rec.get("synopsis", ""))
    ai = "AI-generated" if rec.get("ai_warning") else "Non-AI"
    return dict(rec, region=region, origin=origin, origin_evidence=why, ip_type=ip_type, ai_generated=ai)


def crawl(entries: list[dict], region_map: dict, delay: float = 1.5, log=print) -> list[dict]:
    out = []
    for i, e in enumerate(entries, 1):
        try:
            rec = classify(fetch_show(e), region_map)
            out.append(rec)
            log(f"[{i}/{len(entries)}] {rec['title']} | {rec['language']} | {rec['genre']} | {rec['ai_generated']} | {rec['origin']}")
        except Exception as ex:  # keep going; one bad page shouldn't stop the run
            log(f"[{i}/{len(entries)}] {e['slug']}: FAILED {ex}")
        time.sleep(delay)
    return out


def stride_sample(entries: list[dict], n: int) -> list[dict]:
    if n >= len(entries):
        return entries
    step = len(entries) / n
    return [entries[int(i * step)] for i in range(n)]
