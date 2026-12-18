"""Master daily scrape for all microdrama platforms (run by GitHub Actions at 9 PM IST).

Order (fast + complete sources first, so a slow site can't starve them):
  1. QuickTV   - full catalogue in one request (quicktvdramas.in/api/catalogue)
  2. KukuTV    - kukufm.com 'Popular on Kuku TV' strip (one request)
  3. KukuTV    - kukutv.app incremental crawl (sitemaps + new/updated/stale show pages, capped)
  4. Reports   - output/microdrama_master_report.xlsx (all platforms) + output/kukutv_report.xlsx

Story TV has no public web catalogue (storytv.asia is a landing page); its data comes from the phone
scraper (run_daily.py) when available and is picked up from data/storytv/shows.csv.

  python master_scrape.py                     # everything
  python master_scrape.py --only quicktv      # one platform
  python master_scrape.py --kuku-max-pages 20 # small KukuTV batch for testing
"""

import argparse
import sys
import traceback

from kuku.config import load_config


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", choices=["quicktv", "kukutv", "storizz", "freedrama", "report"], help="run a single step")
    ap.add_argument("--kuku-max-pages", type=int, default=2500)
    ap.add_argument("--kuku-max-minutes", type=float, default=230)
    ap.add_argument("--kuku-delay", type=float, default=2.0)
    ap.add_argument("--storizz-max-pages", type=int, default=1300)
    ap.add_argument("--freedrama-max-pages", type=int, default=1500)
    ap.add_argument("--freedrama-max-minutes", type=float, default=75)
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    region_map = load_config()["region_map"]

    def log(m):
        print(m, flush=True)

    failures = []

    def step(name, fn):
        log(f"\n=== {name} ===")
        try:
            fn()
        except Exception as e:
            failures.append(name)
            log(f"{name} FAILED: {e}\n{traceback.format_exc()}")

    if args.only in (None, "quicktv"):
        from kuku import quicktv
        step("QuickTV catalogue", lambda: quicktv.run(region_map, log=log))
    if args.only in (None, "kukutv"):
        from kuku.web_source import fetch_popular, save_popular
        step("KukuTV popular strip (kukufm.com)", lambda: log(f"saved {save_popular(fetch_popular())}"))
        from kuku import site_daily
        step("KukuTV catalogue (kukutv.app)", lambda: site_daily.run(
            region_map, max_pages=args.kuku_max_pages, max_minutes=args.kuku_max_minutes,
            delay=args.kuku_delay, log=log))
    if args.only in (None, "storizz"):
        from kuku import kuku_family
        step("Storizz catalogue (storizz.kukufm.com)", lambda: kuku_family.run_storizz(
            region_map, max_pages=args.storizz_max_pages, delay=args.kuku_delay, log=log))
    if args.only in (None, "freedrama"):
        from kuku import kuku_family
        step("FreeDrama catalogue (freedrama.app)", lambda: kuku_family.run_freedrama(
            region_map, max_pages=args.freedrama_max_pages, max_minutes=args.freedrama_max_minutes,
            delay=args.kuku_delay, log=log))
    from kuku import master_report, site_report
    step("KukuTV report", lambda: log(site_report.build()))
    step("Master report", lambda: log(master_report.build()))

    log(f"\nFinished. Failed steps: {failures or 'none'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
