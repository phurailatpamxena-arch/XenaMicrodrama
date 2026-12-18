"""Incremental daily crawl of kukutv.app.

Each run:
  1. reads the sitemaps (all ~4,900 shows + last-modified dates),
  2. queues pages to fetch: never-fetched shows first, then shows whose sitemap date changed, then the
     longest-unrefreshed ones; capped by --max-pages and --max-minutes so the job stays polite and bounded,
  3. merges results into data/site/shows.csv (one row per show), logs episode/view changes to
     data/site/episode_history.csv, appends today's split counts to data/site/daily_splits.csv,
  4. flags shows that disappeared from the sitemaps as removed.

The first full pass takes 2 runs at the default cap; after that most days fetch only new or updated shows.
"""

import time
from collections import Counter

from . import today_ist
from .config import ROOT
from .site_source import RateLimited, classify, fetch_show, list_shows
from .store import read_csv, write_csv

SITE = ROOT / "data" / "site"
SHOWS = SITE / "shows.csv"
HISTORY = SITE / "episode_history.csv"
DAILY = SITE / "daily_splits.csv"

SHOW_FIELDS = [
    "slug", "title", "language", "region", "origin", "origin_evidence", "ip_type", "ai_generated", "ai_warning",
    "genre", "tropes", "content_type", "show_type", "episodes", "views", "duration_hours", "completion", "status",
    "is_premium", "monetization", "content_rating", "indian_context", "ip_source", "vo_type", "country_of_origin",
    "language_label", "alternate_languages", "labels", "published_on", "created_on", "updated_at", "synopsis",
    "url", "kuku_id", "first_seen", "last_seen", "last_fetched", "sitemap_lastmod", "lastmod_at_fetch",
    "on_site", "removed_on", "page_status",
]
HISTORY_FIELDS = ["date", "slug", "title", "episodes", "views"]
DAILY_FIELDS = ["date", "dimension", "category", "shows"]
SPLIT_DIMENSIONS = ["ai_generated", "region", "origin", "ip_type", "genre", "language", "content_type", "completion"]


def _build_queue(entries, master, today, refresh_days):
    new, recheck, changed, stale = [], [], [], []
    from datetime import date
    t = date.fromisoformat(today)
    for e in entries:
        m = master.get(e["slug"])
        if m is None or not m.get("last_fetched"):
            new.append(e)
        elif m.get("page_status") == "unparsed":
            recheck.append(e)  # may have been a blocked page, not a real show page
        elif e["sitemap_lastmod"] and e["sitemap_lastmod"] != m.get("lastmod_at_fetch"):
            changed.append(e)
        else:
            age = (t - date.fromisoformat(m["last_fetched"])).days
            if age >= refresh_days:
                stale.append((age, e))
    stale.sort(key=lambda x: -x[0])
    return new, recheck, changed, [e for _, e in stale]


def run(region_map, max_pages=2500, max_minutes=240, delay=2.0, refresh_days=7, log=print,
        data_dir=SITE, list_fn=list_shows, enrich=None, min_entries=100) -> dict:
    """Crawl one KUKU-family site. kukutv.app by default; kuku_family.py passes Storizz / FreeDrama settings."""
    global SHOWS, HISTORY, DAILY
    SHOWS, HISTORY, DAILY = data_dir / "shows.csv", data_dir / "episode_history.csv", data_dir / "daily_splits.csv"
    try:
        return _run(region_map, max_pages, max_minutes, delay, refresh_days, log, list_fn, enrich, min_entries)
    finally:
        SHOWS, HISTORY, DAILY = SITE / "shows.csv", SITE / "episode_history.csv", SITE / "daily_splits.csv"


def _run(region_map, max_pages, max_minutes, delay, refresh_days, log, list_fn, enrich, min_entries) -> dict:
    today = today_ist()
    entries = list_fn()
    log(f"Sitemaps list {len(entries)} shows")
    if len(entries) < min_entries:
        raise RuntimeError(f"Only {len(entries)} shows in sitemaps; site layout may have changed. Aborting so data isn't marked removed.")

    master = {r["slug"]: r for r in read_csv(SHOWS)}
    normalise(master)
    in_sitemap = {e["slug"] for e in entries}

    # sitemap bookkeeping for every show
    for e in entries:
        m = master.setdefault(e["slug"], {"slug": e["slug"], "url": e["url"], "first_seen": today})
        m["last_seen"] = today
        m["sitemap_lastmod"] = e["sitemap_lastmod"]
        m["on_site"] = "yes"
        m["removed_on"] = ""
    removed_today = 0
    for slug, m in master.items():
        if slug not in in_sitemap and m.get("on_site") != "no":
            m["on_site"], m["removed_on"] = "no", today
            removed_today += 1

    new, recheck, changed, stale = _build_queue(entries, master, today, refresh_days)
    queue = (new + recheck + changed + stale)[:max_pages]
    log(f"Queue: {len(new)} never fetched, {len(recheck)} not-found/unparsed to recheck, {len(changed)} updated, "
        f"{len(stale)} due for refresh -> fetching {len(queue)}")

    hist_new = read_csv(HISTORY)
    last_hist = {}  # latest row per show from earlier days, to log only changes
    for h in sorted(hist_new, key=lambda h: h["date"]):
        if h["date"] != today:
            last_hist[h["slug"]] = h
    # a re-run on the same day replaces that show's row for today instead of duplicating it
    hist_new = [h for h in hist_new if not (h["date"] == today and h["slug"] in {e["slug"] for e in queue})]

    deadline = time.time() + max_minutes * 60
    fetched = failed = rate_limits = 0
    stopped = False
    for i, e in enumerate(queue, 1):
        if time.time() > deadline:
            log(f"Time budget reached after {fetched} pages; the rest waits for tomorrow")
            break
        rec = None
        for backoff in (0, 60, 180, 600):
            if backoff:
                log(f"  rate-limited by kukutv.app; pausing {backoff}s (delay now {delay:.1f}s)")
                time.sleep(backoff)
            try:
                raw = fetch_show(e)
                if enrich and raw.get("page_status") == "ok":
                    raw = enrich(raw)
                rec = classify(raw, region_map)
                break
            except RateLimited:
                rate_limits += 1
                delay = min(delay + 0.5, 6.0)  # slow down for the rest of the run
                rec = None
            except Exception as ex:
                rec = ex
                break
        if rec is None:
            log("Still rate-limited after backing off; stopping. The rest waits for the next run.")
            stopped = True
            break
        if isinstance(rec, Exception):
            ex = rec
            failed += 1
            log(f"  [{i}] {e['slug']}: FAILED {ex}")
            if failed >= 25 and failed > fetched:
                log("Too many failures (site down or blocking?); stopping early")
                break
            time.sleep(delay * 3)
            continue
        m = master[e["slug"]]
        if rec.get("page_status") != "ok":
            # listed in the sitemap but the page says 'Show Not Found' (or has no show data): not live
            m["page_status"] = rec.get("page_status", "unparsed")
            m["last_fetched"], m["lastmod_at_fetch"] = today, e["sitemap_lastmod"]
            fetched += 1
            time.sleep(delay)
            continue
        for k in SHOW_FIELDS:
            if k in rec and k not in ("slug", "url"):
                m[k] = rec[k]
        m["last_fetched"] = today
        m["lastmod_at_fetch"] = e["sitemap_lastmod"]
        prev = last_hist.get(e["slug"])
        if prev is None or str(prev.get("episodes")) != str(rec.get("episodes")):
            hist_new.append({"date": today, "slug": e["slug"], "title": rec.get("title", ""),
                             "episodes": rec.get("episodes", ""), "views": rec.get("views", "")})
        fetched += 1
        if fetched % 100 == 0:
            log(f"  fetched {fetched}/{len(queue)}")
            _save(master, hist_new)  # checkpoint so a cancelled job keeps progress
        time.sleep(delay)

    _save(master, hist_new)
    _append_daily_splits(master, today)
    stats = {"date": today, "in_sitemap": len(entries), "fetched": fetched, "failed": failed,
             "rate_limited": rate_limits, "stopped_by_rate_limit": stopped,
             "new_shows": sum(1 for m in master.values() if m.get("first_seen") == today),
             "removed": removed_today,
             "not_found_pages": sum(1 for m in master.values() if m.get("page_status") == "not_found"),
             "never_fetched_left": sum(1 for m in master.values() if m.get("on_site") == "yes" and not m.get("last_fetched"))}
    log(f"Done: {stats}")
    return stats


def _save(master, history):
    rows = sorted(master.values(), key=lambda r: (r.get("first_seen", ""), r.get("slug", "")))
    write_csv(SHOWS, rows, SHOW_FIELDS)
    history.sort(key=lambda h: (h["date"], h["slug"]))
    write_csv(HISTORY, history, HISTORY_FIELDS)


def live_fetched(rows):
    """Shows on the site whose page was fetched and parsed (excludes sitemap entries that say 'Show Not Found')."""
    return [r for r in rows if r.get("on_site") == "yes" and r.get("last_fetched") and r.get("title")
            and r.get("page_status", "ok") in ("ok", "")]


def normalise(master: dict):
    """Rows fetched before page_status existed: an empty title after a fetch means the page had no show."""
    for m in master.values():
        if m.get("last_fetched") and not m.get("title") and not m.get("page_status"):
            m["page_status"] = "not_found"
        elif m.get("title") and not m.get("page_status"):
            m["page_status"] = "ok"


def _append_daily_splits(master, today):
    rows = [r for r in read_csv(DAILY) if r["date"] != today]
    live = live_fetched(master.values())
    rows.append({"date": today, "dimension": "total", "category": "live shows analysed", "shows": len(live)})
    for dim in SPLIT_DIMENSIONS:
        for cat, n in Counter((r.get(dim) or "Unknown") for r in live).most_common():
            rows.append({"date": today, "dimension": dim, "category": cat, "shows": n})
    write_csv(DAILY, rows, DAILY_FIELDS)
