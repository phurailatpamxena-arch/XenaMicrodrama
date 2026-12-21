"""Storizz and FreeDrama: two more KUKU-run microdrama sites, crawled with the same engine as kukutv.app.

Storizz (storizz.kukufm.com) lists every show in its sitemaps, like kukutv.app.
  Pages have language, genre, tropes, episodes, views and publish date, but no Indian-context score, so
  Indian vs non-Indian falls back to the title/synopsis heuristic.

FreeDrama (freedrama.app) lists its shows in sitemaps (since its Dec 2026 redesign). Its show pages only have a
  title and blurb, but ~90% of its shows are KukuTV or Storizz shows under the same slug, so their data is
  copied from there; the rest are read from FreeDrama's page (title + blurb only, so language is Unknown).

Both sites' robots.txt, like kukutv.app's, only allow search engines on show pages; crawls are paced and capped.
"""

import html
import re
import time
import urllib.error
from collections import Counter
from datetime import date

from . import today_ist
from .config import ROOT
from .site_daily import DAILY_FIELDS, SHOW_FIELDS, SITE, SPLIT_DIMENSIONS, run as run_site
from .site_source import RateLimited, _get, classify, list_shows
from .store import read_csv, write_csv

STORIZZ_DIR = ROOT / "data" / "storizz"
FREEDRAMA_DIR = ROOT / "data" / "freedrama"
STORIZZ_SITEMAP = "https://storizz.kukufm.com/sitemap.xml"
FREEDRAMA = "https://freedrama.app"


def run_storizz(region_map, max_pages=1300, max_minutes=60, delay=2.0, log=print) -> dict:
    return run_site(region_map, max_pages=max_pages, max_minutes=max_minutes, delay=delay, log=log,
                    data_dir=STORIZZ_DIR, list_fn=lambda: list_shows(STORIZZ_SITEMAP), min_entries=50)


def _rows(folder) -> dict:
    return {r["slug"]: r for r in read_csv(ROOT / "data" / folder / "shows.csv")
            if r.get("page_status") == "ok" and r.get("on_site") == "yes"}


def _kukutv_rows() -> dict:
    return {r["slug"]: r for r in read_csv(SITE / "shows.csv")}


def _freedrama_page(slug: str) -> dict:
    """FreeDrama's own show page (since its Dec 2026 redesign) only carries a title and a short blurb."""
    try:
        page = _get(f"{FREEDRAMA}/show/{slug}", check_rate_limit=True)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {"page_status": "not_found"}
        raise
    if re.search(r"<title>\s*(Page|Show) Not Found", page, re.I):
        return {"page_status": "not_found"}
    meta = dict(re.findall(r'<meta (?:property|name)="(og:title|og:description)" content="([^"]*)"', page))
    desc = html.unescape(meta.get("og:description", ""))
    desc = re.sub(r"^Watch .*? full episodes on Free Drama\.\s*", "", desc)
    return {"title": html.unescape(meta.get("og:title", "")), "synopsis": desc[:300],
            "page_status": "ok" if meta.get("og:title") else "unparsed"}


FD_FIELDS = SHOW_FIELDS + ["matched_from"]
COPY = [f for f in SHOW_FIELDS if f not in ("slug", "url", "first_seen", "last_seen", "last_fetched", "sitemap_lastmod",
                                             "lastmod_at_fetch", "on_site", "removed_on", "page_status")]


def run_freedrama(region_map, delay=2.0, refresh_days=7, max_pages=600, log=print, **_ignored) -> dict:
    """FreeDrama's catalogue comes from its sitemaps (allowed by robots.txt). Each show is matched by slug to
    KukuTV or Storizz, whose pages carry language, genre, AI and origin data. Only shows on neither site have
    their FreeDrama page read (title + blurb), and origin for those comes from the names in the blurb."""
    today = today_ist()
    entries = list_shows(f"{FREEDRAMA}/sitemap.xml", marker="/title/", url_fn=lambda s: f"{FREEDRAMA}/show/{s}")
    log(f"FreeDrama sitemaps list {len(entries)} shows")
    if len(entries) < 100:
        raise RuntimeError(f"Only {len(entries)} FreeDrama shows in sitemaps; aborting so data isn't marked removed.")
    kk, sz = _rows("site"), _rows("storizz")
    path = FREEDRAMA_DIR / "shows.csv"
    old = {r["slug"]: r for r in read_csv(path) if r.get("matched_from")}  # rows from the old crawler are dropped
    master, fetched = {}, 0
    for e in entries:
        s = e["slug"]
        prev = old.get(s, {})
        m = {"slug": s, "url": f"{FREEDRAMA}/title/{s}", "first_seen": prev.get("first_seen") or today,
             "last_seen": today, "sitemap_lastmod": e["sitemap_lastmod"], "on_site": "yes", "removed_on": ""}
        src = kk.get(s) or sz.get(s)
        if src:
            m.update({k: src.get(k, "") for k in COPY})
            m.update(matched_from="KukuTV" if s in kk else "Storizz", page_status="ok", last_fetched=src.get("last_fetched", ""))
        else:
            age_ok = prev.get("matched_from") == "FreeDrama page" and prev.get("last_fetched") and \
                (date.fromisoformat(today) - date.fromisoformat(prev["last_fetched"])).days < refresh_days
            if age_ok or fetched >= max_pages:
                m.update({k: v for k, v in prev.items() if k in FD_FIELDS and k not in m})
            else:
                try:
                    rec = _freedrama_page(s)
                except RateLimited:
                    log("  rate-limited by freedrama.app; pausing 120s")
                    time.sleep(120)
                    rec = {"page_status": "unparsed"}
                except Exception as ex:
                    log(f"  {s}: FAILED {ex}")
                    rec = {"page_status": "unparsed"}
                fetched += 1
                time.sleep(delay)
                if rec.get("page_status") == "ok":
                    rec = classify(dict(rec, language=""), region_map)
                    m.update({k: rec.get(k, "") for k in COPY if k in rec})
                m.update(matched_from="FreeDrama page", page_status=rec.get("page_status"), last_fetched=today)
        master[s] = m
    removed = 0
    for s, r in old.items():
        if s not in master:
            master[s] = dict(r, on_site="no", removed_on=r.get("removed_on") or today)
            removed += r.get("on_site") == "yes"
    rows = sorted(master.values(), key=lambda r: (r.get("first_seen", ""), r["slug"]))
    write_csv(path, rows, FD_FIELDS)
    live = [r for r in rows if r.get("on_site") == "yes" and r.get("page_status") == "ok"]
    daily = [r for r in read_csv(FREEDRAMA_DIR / "daily_splits.csv") if r["date"] != today and r.get("dimension")]
    daily.append({"date": today, "dimension": "total", "category": "live shows analysed", "shows": len(live)})
    for dim in SPLIT_DIMENSIONS + ["matched_from"]:
        for cat, n in Counter((r.get(dim) or "Unknown") for r in live).most_common():
            daily.append({"date": today, "dimension": dim, "category": cat, "shows": n})
    write_csv(FREEDRAMA_DIR / "daily_splits.csv", daily, DAILY_FIELDS)
    stats = {"date": today, "in_sitemap": len(entries), "matched_kukutv": sum(r.get("matched_from") == "KukuTV" for r in live),
             "matched_storizz": sum(r.get("matched_from") == "Storizz" for r in live),
             "own_page": sum(r.get("matched_from") == "FreeDrama page" for r in live), "pages_fetched": fetched,
             "new_shows": sum(r.get("first_seen") == today for r in rows), "removed": removed}
    log(f"Done: {stats}")
    return stats
