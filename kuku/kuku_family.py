"""Storizz and FreeDrama: two more KUKU-run microdrama sites, crawled with the same engine as kukutv.app.

Storizz (storizz.kukufm.com) lists every show in its sitemaps, like kukutv.app.
  Pages have language, genre, tropes, episodes, views and publish date, but no Indian-context score, so
  Indian vs non-Indian falls back to the title/synopsis heuristic.

FreeDrama (freedrama.app) has no show sitemap. Its shows are KukuTV shows under the same slugs (a subset of
  them), so the candidate list is every KukuTV show plus any title linked from FreeDrama's home and
  New & Hot pages. A page that says 'Show not found' means that show isn't on FreeDrama. FreeDrama pages carry
  no AI or Indian-context fields, so those are copied from the matching KukuTV record.

Both sites' robots.txt, like kukutv.app's, only allow search engines on show pages; crawls are paced and capped.
"""

import re

from .config import ROOT
from .site_daily import SITE, run as run_site
from .site_source import _get, list_shows
from .store import read_csv

STORIZZ_DIR = ROOT / "data" / "storizz"
FREEDRAMA_DIR = ROOT / "data" / "freedrama"
STORIZZ_SITEMAP = "https://storizz.kukufm.com/sitemap.xml"
FREEDRAMA = "https://freedrama.app"


def run_storizz(region_map, max_pages=1300, max_minutes=60, delay=2.0, log=print) -> dict:
    return run_site(region_map, max_pages=max_pages, max_minutes=max_minutes, delay=delay, log=log,
                    data_dir=STORIZZ_DIR, list_fn=lambda: list_shows(STORIZZ_SITEMAP), min_entries=50)


def _kukutv_rows() -> dict:
    return {r["slug"]: r for r in read_csv(SITE / "shows.csv")}


def freedrama_candidates(log=print) -> list[dict]:
    slugs = {}
    for slug, r in _kukutv_rows().items():
        if r.get("on_site") == "yes":
            slugs[slug] = ""
    for path in ("/", "/new-and-hot"):
        try:
            page = _get(FREEDRAMA + path)
        except Exception as e:  # discovery is a bonus; the KukuTV list is the main source
            log(f"  FreeDrama {path}: {e}")
            continue
        for s in re.findall(r'href="/title/([^"/?#]+)"', page):
            slugs.setdefault(s, "")
    return [{"slug": s, "url": f"{FREEDRAMA}/title/{s}", "sitemap_lastmod": ""} for s in sorted(slugs)]


def run_freedrama(region_map, max_pages=1500, max_minutes=75, delay=2.0, refresh_days=7, log=print) -> dict:
    kk = _kukutv_rows()
    copy = ("ai_warning", "indian_context", "ip_source", "vo_type", "tropes", "content_type", "kuku_id")

    def enrich(rec):
        src = kk.get(rec.get("slug", ""))
        if src:
            for k in copy:
                if src.get(k) and not rec.get(k):
                    rec[k] = src[k]
        return rec

    return run_site(region_map, max_pages=max_pages, max_minutes=max_minutes, delay=delay,
                    refresh_days=refresh_days, log=log, data_dir=FREEDRAMA_DIR,
                    list_fn=lambda: freedrama_candidates(log), enrich=enrich, min_entries=100)
