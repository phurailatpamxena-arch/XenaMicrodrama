"""Drive the KUKU TV app over ADB: scroll feeds, swipe rails, open show pages, and collect raw records."""

import re
import time
import unicodedata
from pathlib import Path

from . import now_ist
from .adb import Adb, AdbError
from .ui import extract_cards, extract_detail, find_by_text, horizontal_rails, parse, screen_signature


def show_key(title: str) -> str:
    t = unicodedata.normalize("NFKC", title).lower()
    t = re.sub(r"[^\w]+", "-", t, flags=re.UNICODE).strip("-")
    return t or "untitled"


class Crawler:
    def __init__(self, adb: Adb, cfg: dict, log=print, debug_dir: Path | None = None):
        self.adb = adb
        self.cfg = cfg
        self.log = log
        self.stop = cfg["nav_stopwords"]
        self.shows: dict[str, dict] = {}
        self.details_done = 0
        self.debug_dir = debug_dir
        self.package = ""

    # ------------------------------------------------------------------
    def resolve_package(self) -> str:
        pkg = self.cfg.get("app_package") or self.adb.find_package(self.cfg["app_package_hints"])
        if not pkg:
            cands = self.adb.candidate_packages(self.cfg["app_package_hints"])
            raise AdbError(
                "Could not find the KUKU TV app on the phone. Matching packages: "
                f"{cands or 'none'}. Set \"app_package\" in config.json to the right one."
            )
        self.package = pkg
        return pkg

    def _snap(self, name: str, xml: str):
        if self.debug_dir:
            self.debug_dir.mkdir(parents=True, exist_ok=True)
            (self.debug_dir / f"{name}.xml").write_text(xml, encoding="utf-8")

    def _dump(self):
        xml = self.adb.dump_ui()
        return xml, parse(xml)

    def _record_cards(self, cards: list[dict], tab: str) -> list[dict]:
        new = []
        for c in cards:
            key = show_key(c["title"])
            rec = self.shows.get(key)
            if rec is None:
                rec = {
                    "show_id": key, "title": c["title"], "sections": [], "badges": [], "card_text": [],
                    "card_episodes": None, "tabs": [], "detail": None, "seen_at": now_ist(),
                }
                self.shows[key] = rec
                new.append(c)
            for field_, vals in (("sections", [c["section"]]), ("badges", c["badges"]), ("card_text", c["labels"]), ("tabs", [tab])):
                for v in vals:
                    if v and v not in rec[field_]:
                        rec[field_].append(v)
            if c["episodes"]:
                rec["card_episodes"] = max(rec["card_episodes"] or 0, c["episodes"])
        return new

    def _ensure_in_app(self):
        if self.package and self.adb.current_package() != self.package:
            self.log("  left the app, pressing back")
            self.adb.back()
            time.sleep(1.5)
            if self.adb.current_package() != self.package:
                self.log("  relaunching app")
                self.adb.launch(self.package)
                time.sleep(self.cfg["app_start_wait_seconds"])

    def _open_details(self, new_cards: list[dict], screen_sig: str):
        if not self.cfg["open_details"]:
            return
        for c in new_cards:
            key = show_key(c["title"])
            if self.details_done >= self.cfg["max_details_per_run"]:
                return
            if self.shows[key]["detail"] is not None:
                continue
            try:
                self.adb.tap(*c["tap"])
                time.sleep(self.cfg["detail_wait_seconds"])
                xml, root = self._dump()
                if screen_signature(root) == screen_sig:
                    continue  # tap did nothing
                self._snap(f"detail_{key[:40]}", xml)
                self.shows[key]["detail"] = extract_detail(root, self.stop)
                self.details_done += 1
                self.log(f"    detail: {c['title']} -> eps={self.shows[key]['detail']['episodes']} lang={self.shows[key]['detail']['language'] or '?'}")
            except AdbError as e:
                self.log(f"    detail failed for {c['title']}: {e}")
            finally:
                self.adb.back()
                time.sleep(1.2)
                self._ensure_in_app()

    # ------------------------------------------------------------------
    def crawl(self) -> dict[str, dict]:
        pkg = self.resolve_package()
        self.log(f"App package: {pkg}")
        if not self.adb.wake_and_check_unlocked():
            raise AdbError("The phone is locked. Unlock it (or set screen lock to None/Swipe for the daily run).")
        self.adb.force_stop(pkg)
        self.adb.launch(pkg)
        time.sleep(self.cfg["app_start_wait_seconds"])

        for tab in self.cfg["tabs_to_visit"] or [""]:
            if tab:
                _, root = self._dump()
                node = find_by_text(root, tab)
                if not node:
                    self.log(f"Tab '{tab}' not found on screen, skipping")
                    continue
                self.adb.tap(*node.center)
                time.sleep(3)
            self._crawl_feed(tab or "home")
        return self.shows

    def _crawl_feed(self, tab: str):
        self.log(f"Crawling feed: {tab}")
        no_new, last_sig = 0, None
        for step in range(self.cfg["max_vertical_scrolls"]):
            xml, root = self._dump()
            sig = screen_signature(root)
            if step == 0:
                self._snap(f"feed_{tab}_0", xml)
            if sig == last_sig:
                self.log("  reached end of feed")
                break
            last_sig = sig
            before = len(self.shows)
            new_cards = self._record_cards(extract_cards(root, self.stop), tab)
            self._open_details(new_cards, sig)

            # horizontal rails on this screen
            for rail in horizontal_rails(root)[: self.cfg["max_rails_per_screen"]]:
                b = rail.bounds
                y = (b[1] + b[3]) // 2
                rail_sig = None
                for _ in range(self.cfg["max_horizontal_swipes"]):
                    self.adb.swipe(b[0] + int(rail.width * 0.85), y, b[0] + int(rail.width * 0.15), y, 400)
                    time.sleep(0.8)
                    _, r2 = self._dump()
                    s2 = screen_signature(r2)
                    if s2 == rail_sig:
                        break
                    rail_sig = s2
                    rail_new = self._record_cards(extract_cards(r2, self.stop), tab)
                    self._open_details(rail_new, s2)
                    if not rail_new:
                        break

            gained = len(self.shows) - before
            self.log(f"  screen {step + 1}: +{gained} titles (total {len(self.shows)})")
            no_new = 0 if gained else no_new + 1
            if no_new >= self.cfg["stop_after_scrolls_without_new"]:
                self.log("  no new titles for a while, moving on")
                break
            self.adb.scroll_down()
            time.sleep(1.5)
