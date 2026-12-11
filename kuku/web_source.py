"""Public web source: the 'Popular on Kuku TV' strip on kukufm.com (about 20 titles, ranked).

Runs anywhere (including GitHub Actions) because it needs no phone. It records which KUKU TV titles are
being promoted each day; it carries no language or genre labels, so the phone scrape stays the main source.
"""

import csv
import html
import re
import urllib.request

from . import today_ist
from .store import WEB

URL = "https://kukufm.com/"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
CARD_RE = re.compile(r'href="https://kukutv\.app/show/([^"]+)".{0,1500}?alt="([^"]*)"', re.S)


def fetch_popular() -> list[dict]:
    req = urllib.request.Request(URL, headers={"User-Agent": UA, "Accept-Language": "en-IN,en;q=0.9"})
    with urllib.request.urlopen(req, timeout=60) as r:
        page = r.read().decode("utf-8", "replace")
    start = page.find("PopularOnKukuTv")
    if start < 0:
        raise RuntimeError("'Popular on Kuku TV' section not found on kukufm.com (page layout changed?)")
    section = page[start:start + 200_000]
    seen, rows = set(), []
    for slug, title in CARD_RE.findall(section):
        if slug in seen:
            continue
        seen.add(slug)
        rows.append({"date": today_ist(), "rank": len(rows) + 1, "title": html.unescape(title), "slug": slug})
    if not rows:
        raise RuntimeError("No KUKU TV titles parsed from kukufm.com")
    return rows


def save_popular(rows: list[dict]):
    WEB.mkdir(parents=True, exist_ok=True)
    path = WEB / f"{rows[0]['date']}.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["date", "rank", "title", "slug"])
        w.writeheader()
        w.writerows(rows)
    return path
