"""QuickTV (ShareChat) catalogue from quicktvdramas.in.

The public catalogue page loads every series from one script: https://www.quicktvdramas.in/api/catalogue
(`window.CATALOGUE = [...]`). One request per day gives the full catalogue with language, genres, type
(AI / OG = original / OGDubbed = dubbed), release date, episode count and popularity rank.
"""

import json
import urllib.request
from collections import Counter

from . import today_ist
from .config import ROOT
from .store import read_csv, write_csv

URL = "https://www.quicktvdramas.in/api/catalogue"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"

DIR = ROOT / "data" / "quicktv"
SHOWS = DIR / "shows.csv"
HISTORY = DIR / "episode_history.csv"
DAILY = DIR / "daily_splits.csv"

INTERNATIONAL = {"English", "Indonesian", "Arabic", "Spanish", "Portuguese", "Thai", "Vietnamese", "Filipino", "Korean"}
TYPE_LABEL = {"AI": "AI", "OG": "Original", "OGDubbed": "Dubbed"}
GENERIC = {"Drama"}

FIELDS = ["show_id", "title", "language", "region", "origin", "origin_evidence", "type", "ai_generated", "genre",
          "genres", "episodes", "minutes", "released", "rank", "rank_in_language", "url", "synopsis",
          "first_seen", "last_seen", "on_site", "removed_on"]
SPLITS = ["ai_generated", "region", "origin", "type", "genre", "language"]


def fetch() -> list[dict]:
    req = urllib.request.Request(URL, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=90) as r:
        text = r.read().decode("utf-8", "replace")
    data = json.loads(text[text.index("["): text.rindex("]") + 1])
    if len(data) < 50:
        raise RuntimeError(f"QuickTV catalogue returned only {len(data)} series; aborting")
    return data


def classify(s: dict, region_map: dict) -> dict:
    lang = s.get("lang") or "Unknown"
    region = next((r for r, langs in region_map.items() if lang in langs),
                  "Other / International" if lang != "Unknown" else "Unknown")
    t = s.get("type", "")
    if t == "OGDubbed":
        origin, why = "Non-Indian", "dubbed (type OGDubbed)"
    elif lang in INTERNATIONAL:
        origin, why = "Non-Indian", f"international language {lang}"
    else:
        origin, why = "Indian", f"{TYPE_LABEL.get(t, t)} in {lang}"
    genres = s.get("genres") or []
    primary = next((g for g in genres if g not in GENERIC), genres[0] if genres else "Unclassified")
    return {
        "show_id": str(s.get("id", "")),
        "title": s.get("title", ""),
        "language": lang,
        "region": region,
        "origin": origin,
        "origin_evidence": why,
        "type": TYPE_LABEL.get(t, t or "Unknown"),
        "ai_generated": "AI-generated" if t == "AI" else "Non-AI",
        "genre": primary,
        "genres": "; ".join(genres),
        "episodes": s.get("eps", ""),
        "minutes": s.get("mins", ""),
        "released": s.get("released", ""),
        "rank": s.get("rank", ""),
        "rank_in_language": s.get("rankInLang", ""),
        "url": f"https://www.quicktvdramas.in/catalogue.html#/series/{s.get('id', '')}",
        "synopsis": (s.get("desc") or "")[:300],
    }


def run(region_map, log=print) -> dict:
    today = today_ist()
    rows = [classify(s, region_map) for s in fetch()]
    log(f"QuickTV: {len(rows)} series in catalogue")

    master = {r["show_id"]: r for r in read_csv(SHOWS)}
    seen = set()
    new = 0
    for r in rows:
        seen.add(r["show_id"])
        old = master.get(r["show_id"])
        if old is None:
            new += 1
        r["first_seen"] = old["first_seen"] if old else today
        r["last_seen"], r["on_site"], r["removed_on"] = today, "yes", ""
        master[r["show_id"]] = r
    removed = 0
    for sid, m in master.items():
        if sid not in seen and m.get("on_site") != "no":
            m["on_site"], m["removed_on"] = "no", today
            removed += 1
    write_csv(SHOWS, sorted(master.values(), key=lambda r: (r.get("first_seen", ""), r["show_id"])), FIELDS)

    # episode history: one row whenever a series' episode count changes
    hist = read_csv(HISTORY)
    last = {}
    for h in sorted(hist, key=lambda h: h["date"]):
        if h["date"] != today:
            last[h["show_id"]] = h["episodes"]
    hist = [h for h in hist if h["date"] != today]
    for r in rows:
        if str(last.get(r["show_id"])) != str(r["episodes"]):
            hist.append({"date": today, "show_id": r["show_id"], "title": r["title"], "episodes": r["episodes"]})
    write_csv(HISTORY, sorted(hist, key=lambda h: (h["date"], h["show_id"])), ["date", "show_id", "title", "episodes"])

    daily = [d for d in read_csv(DAILY) if d["date"] != today]
    daily.append({"date": today, "dimension": "total", "category": "live shows analysed", "shows": len(rows)})
    for dim in SPLITS:
        for cat, n in Counter(r[dim] or "Unknown" for r in rows).most_common():
            daily.append({"date": today, "dimension": dim, "category": cat, "shows": n})
    write_csv(DAILY, daily, ["date", "dimension", "category", "shows"])

    stats = {"series": len(rows), "new": new, "removed": removed}
    log(f"QuickTV done: {stats}")
    return stats
