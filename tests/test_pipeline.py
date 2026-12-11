"""Offline tests: parse sample app screens, classify, store two days of data and build the Excel report."""

import tempfile
import unittest
from pathlib import Path

from openpyxl import load_workbook

import kuku.report as report
import kuku.store as store
from kuku.classify import classify_show, detect_language
from kuku.collect import show_key
from kuku.config import load_config
from kuku.ui import extract_cards, extract_detail, horizontal_rails, parse

FIX = Path(__file__).parent / "fixtures"
CFG = load_config()


def read(name):
    return (FIX / name).read_text(encoding="utf-8")


class ParseTests(unittest.TestCase):
    def test_cards(self):
        root = parse(read("home.xml"))
        cards = {c["title"]: c for c in extract_cards(root, CFG["nav_stopwords"])}
        self.assertEqual(set(cards), {
            "Love ki Century", "Daayan Dulha Le Jayegi", "I Married a Broken Soldier, He Was a Duke",
            "காதல் கல்யாணம்", "Mechanic Annayya", "El Repartidor Multimillonario",
        })
        self.assertEqual(cards["Love ki Century"]["section"], "Trending in Hindi")
        self.assertEqual(cards["Love ki Century"]["episodes"], 60)
        self.assertIn("AI", cards["Daayan Dulha Le Jayegi"]["badges"])
        self.assertEqual(cards["Mechanic Annayya"]["section"], "Tamil Dramas")
        self.assertEqual(len(horizontal_rails(root)), 2)

    def test_detail(self):
        d = extract_detail(parse(read("detail.xml")), CFG["nav_stopwords"])
        self.assertEqual(d["episodes"], 72)
        self.assertEqual(d["language"], "Hindi")
        self.assertIn("Horror", d["tags"])
        self.assertTrue(d["description"].startswith("A cursed groom"))
        self.assertEqual(d["dates"], ["12 Nov 2026"])


class ClassifyTests(unittest.TestCase):
    def test_language(self):
        self.assertEqual(detect_language("Love ki Century")[0], "Hindi")
        self.assertEqual(detect_language("காதல் கல்யாணம்")[0], "Tamil")
        self.assertEqual(detect_language("Mechanic Annayya")[0], "Telugu")
        self.assertEqual(detect_language("El Repartidor Multimillonario")[0], "Spanish")
        self.assertEqual(detect_language("She Refused the Don")[0], "English")
        self.assertEqual(detect_language("x", "Kannada"), ("Kannada", "app_label"))

    def _rec(self, title, **kw):
        base = {"show_id": show_key(title), "title": title, "sections": [], "badges": [], "tabs": [], "detail": None}
        base.update(kw)
        return base

    def test_show(self):
        detail = extract_detail(parse(read("detail.xml")), CFG["nav_stopwords"])
        r = classify_show(self._rec("Daayan Dulha Le Jayegi", badges=["AI"], sections=["Trending in Hindi"], detail=detail), CFG)
        self.assertEqual((r["language"], r["region"], r["origin"], r["ai_generated"], r["primary_genre"], r["episode_count"]),
                         ("Hindi", "North", "Indian", "AI-generated", "Horror / Supernatural", 72))
        r = classify_show(self._rec("El Repartidor Multimillonario", badges=["Dubbed"]), CFG)
        self.assertEqual((r["language"], r["region"], r["origin"]), ("Spanish", "Other / International", "Non-Indian"))
        r = classify_show(self._rec("Mechanic Annayya", sections=["Tamil Dramas"]), CFG)
        self.assertEqual(r["region"], "South")
        r = classify_show(self._rec("I Married a Broken Soldier, He Was a Duke"), CFG)
        self.assertEqual((r["origin"], r["ai_generated"]), ("Non-Indian", "Non-AI (not labelled AI)"))


class StoreReportTests(unittest.TestCase):
    def test_two_days(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for mod in (store, report):
                mod.CATALOG = tmp / "data" / "catalog.csv"
                mod.HISTORY = tmp / "data" / "episode_history.csv"
                mod.SNAPSHOTS = tmp / "data" / "snapshots"
                mod.WEB = tmp / "data" / "web_popular"
            report.OUT = tmp / "output"
            report.XLSX = report.OUT / "kuku_tv_report.xlsx"

            root = parse(read("home.xml"))
            recs = []
            for c in extract_cards(root, CFG["nav_stopwords"]):
                recs.append({"show_id": show_key(c["title"]), "title": c["title"], "sections": [c["section"]],
                             "badges": c["badges"], "tabs": ["home"], "detail": None, "card_episodes": c["episodes"]})
            day1 = [classify_show(r, CFG) for r in recs]
            store.write_snapshot(day1, "2026-12-09"); store.append_history(day1, "2026-12-09")
            store.merge_into_catalog(day1, "2026-12-09")

            recs[0]["card_episodes"] = 66  # Love ki Century got 6 new episodes
            recs.append({"show_id": "naya-show", "title": "Naya Show Pyaar Ka", "sections": [], "badges": [],
                         "tabs": ["home"], "detail": None, "card_episodes": 10})
            day2 = [classify_show(r, CFG) for r in recs]
            store.write_snapshot(day2, "2026-12-10"); store.append_history(day2, "2026-12-10")
            catalog, new = store.merge_into_catalog(day2, "2026-12-10")
            self.assertEqual([n["title"] for n in new], ["Naya Show Pyaar Ka"])
            self.assertEqual(len(catalog), 7)

            path = report.build_report()
            wb = load_workbook(path)
            self.assertEqual(wb.sheetnames[:4], ["Summary", "Upload Frequency", "Daily Trend", "Catalog"])
            uf = wb["Upload Frequency"]
            rows = {uf.cell(r, 1).value: (uf.cell(r, 2).value, uf.cell(r, 4).value) for r in range(5, 7)}
            self.assertEqual(rows["2026-12-10"], (1, 6))  # 1 new title, 6 new episodes


if __name__ == "__main__":
    unittest.main()
