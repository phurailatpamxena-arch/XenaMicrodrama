"""KUKU TV daily content scrape.

  python run_daily.py                 # scrape the phone app, classify, update data/ + Excel, push to GitHub
  python run_daily.py --dump          # calibration: save the current phone screen + show what the parser sees
  python run_daily.py --source web    # only the public kukufm.com 'Popular on Kuku TV' strip (used by GitHub Actions)
  python run_daily.py --report-only   # rebuild the Excel/CSV report from stored data
"""

import argparse
import json
import shutil
import subprocess
import sys
import traceback
from pathlib import Path

from kuku import now_ist, today_ist
from kuku.config import ROOT, load_config

LOGS = ROOT / "logs"


class Logger:
    def __init__(self):
        LOGS.mkdir(exist_ok=True)
        self.f = (LOGS / f"{today_ist()}.log").open("a", encoding="utf-8")

    def __call__(self, msg: str):
        line = f"[{now_ist()}] {msg}"
        print(line, flush=True)
        self.f.write(line + "\n")
        self.f.flush()


def run_phone(cfg, log, args) -> int:
    from kuku.adb import Adb
    from kuku.classify import classify_show
    from kuku.collect import Crawler
    from kuku.store import append_history, merge_into_catalog, write_snapshot

    adb = Adb(args.serial)
    log(f"Phone connected: {adb.serial}  screen {adb.screen_size()}")
    debug = ROOT / "debug" / today_ist() if args.debug else None
    if args.no_details:
        cfg["open_details"] = False
    crawler = Crawler(adb, cfg, log=log, debug_dir=debug)
    shows = crawler.crawl()
    log(f"Collected {len(shows)} titles ({crawler.details_done} detail pages opened)")
    if not shows:
        log("Nothing collected. Run 'python run_daily.py --dump' with the app open to calibrate.")
        return 2

    date = today_ist()
    classified = [classify_show(rec, cfg) for rec in shows.values()]
    write_snapshot(classified, date)
    append_history(classified, date)
    _, new_rows = merge_into_catalog(classified, date)
    log(f"Catalog updated: {len(new_rows)} new titles today")
    return 0


def run_web(log) -> int:
    from kuku.web_source import fetch_popular, save_popular
    rows = fetch_popular()
    path = save_popular(rows)
    log(f"Web strip: {len(rows)} titles -> {path.relative_to(ROOT)}")
    return 0


def run_dump(cfg, args):
    from kuku.adb import Adb
    from kuku.ui import extract_cards, extract_detail, horizontal_rails, parse

    adb = Adb(args.serial)
    out = ROOT / "debug" / "dump"
    out.mkdir(parents=True, exist_ok=True)
    print(f"Phone: {adb.serial}  screen {adb.screen_size()}")
    print("Packages matching hints:", adb.candidate_packages(cfg["app_package_hints"] + ["tv"])[:30])
    print("App in front:", adb.current_package())
    xml = adb.dump_ui()
    (out / "screen.xml").write_text(xml, encoding="utf-8")
    adb.screenshot(str(out / "screen.png"))
    root = parse(xml)
    cards = extract_cards(root, cfg["nav_stopwords"])
    print(f"\nShow cards found on this screen: {len(cards)}")
    for c in cards:
        print(f"  - {c['title']!r:45}  section={c['section']!r}  badges={c['badges']}  eps={c['episodes']}")
    print(f"\nHorizontal rails: {len(horizontal_rails(root))}")
    d = extract_detail(root, cfg["nav_stopwords"])
    print("\nIf this is a show page, detail parse gives:")
    print(json.dumps({k: d[k] for k in ('episodes', 'language', 'tags', 'dates')}, ensure_ascii=False, indent=2))
    print(f"\nSaved {out / 'screen.xml'} and screen.png")
    return 0


def git_push(log, message: str) -> None:
    git = shutil.which("git")
    if not git or not (ROOT / ".git").exists():
        log("git not available or folder is not a git repo; skipping push")
        return

    def g(*a, check=True):
        p = subprocess.run([git, *a], cwd=ROOT, capture_output=True, text=True)
        if check and p.returncode != 0:
            raise RuntimeError(f"git {' '.join(a)}: {p.stderr.strip() or p.stdout.strip()}")
        return p.stdout

    g("add", "data", "output")
    if not g("status", "--porcelain", "data", "output").strip():
        log("No data changes to commit")
        return
    g("commit", "-m", message)
    # GitHub Actions may have added web-strip files since our last pull; replay our commit on top.
    p = subprocess.run([git, "pull", "--rebase", "-X", "theirs", "origin", "main"], cwd=ROOT, capture_output=True, text=True)
    if p.returncode != 0:
        g("rebase", "--abort", check=False)
        raise RuntimeError(f"git pull --rebase failed, commit kept locally (push manually): {p.stderr.strip()}")
    g("push", "origin", "HEAD:main")
    log("Pushed results to GitHub")


def git_pull(log):
    git = shutil.which("git")
    if git and (ROOT / ".git").exists():
        p = subprocess.run([git, "pull", "--rebase", "--autostash", "origin", "main"], cwd=ROOT, capture_output=True, text=True)
        log("git pull: " + (p.stdout.strip().splitlines() or [p.stderr.strip()])[-1] if (p.stdout or p.stderr) else "git pull done")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=["phone", "web", "both"], default="phone")
    ap.add_argument("--dump", action="store_true", help="save + parse the current phone screen, then exit")
    ap.add_argument("--report-only", action="store_true")
    ap.add_argument("--no-details", action="store_true", help="don't open show pages (faster, no episode counts)")
    ap.add_argument("--no-push", action="store_true", help="don't commit/push to GitHub")
    ap.add_argument("--debug", action="store_true", help="save every screen dump under debug/<date>/")
    ap.add_argument("--serial", help="adb device serial if more than one phone is connected")
    args = ap.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    cfg = load_config()
    if args.dump:
        return run_dump(cfg, args)

    log = Logger()
    code = 0
    try:
        if not args.no_push and not args.report_only:
            git_pull(log)
        if not args.report_only:
            if args.source in ("web", "both"):
                try:
                    run_web(log)
                except Exception as e:  # web strip is optional
                    log(f"Web strip failed: {e}")
                    code = code or (1 if args.source == "web" else 0)
            if args.source in ("phone", "both"):
                code = run_phone(cfg, log, args) or code
        from kuku.report import build_report
        path = build_report()
        log(f"Report written: {path.relative_to(ROOT)}")
        if not args.no_push and not args.report_only and code == 0:
            git_push(log, f"data: KUKU TV {args.source} scrape {today_ist()}")
    except Exception as e:
        log(f"FAILED: {e}")
        log(traceback.format_exc())
        return 1
    return code


if __name__ == "__main__":
    sys.exit(main())
