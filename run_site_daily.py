"""Daily kukutv.app crawl + report (run by GitHub Actions; also works locally).

  python run_site_daily.py                         # default: up to 2500 pages / 240 minutes
  python run_site_daily.py --max-pages 20          # quick local test
  python run_site_daily.py --report-only
"""

import argparse
import sys

from kuku.config import load_config


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--max-pages", type=int, default=2500)
    ap.add_argument("--max-minutes", type=float, default=240)
    ap.add_argument("--delay", type=float, default=2.0, help="seconds between page requests")
    ap.add_argument("--refresh-days", type=int, default=7, help="re-fetch unchanged shows after this many days")
    ap.add_argument("--report-only", action="store_true")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    from kuku import site_daily, site_report
    if not args.report_only:
        site_daily.run(load_config()["region_map"], max_pages=args.max_pages, max_minutes=args.max_minutes,
                       delay=args.delay, refresh_days=args.refresh_days, log=lambda m: print(m, flush=True))
    print("Report:", site_report.build())
    return 0


if __name__ == "__main__":
    sys.exit(main())
