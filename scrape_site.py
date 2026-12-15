"""Scrape kukutv.app show pages into an Excel + CSV file.

  python scrape_site.py --limit 50            # sample: 50 shows spread evenly across the catalog
  python scrape_site.py --limit 0             # every show in the sitemaps (~4,900 pages, ~2 hours at 1.5 s/page)

Note: kukutv.app's robots.txt disallows show pages for generic crawlers; keep --delay gentle.
"""

import argparse
import sys
from collections import Counter
from datetime import date

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Font

from kuku import now_ist, today_ist
from kuku.config import ROOT, load_config
from kuku.report import BODY_FONT, TITLE_FONT, _autowidth, _write_table
from kuku.site_source import crawl, list_shows, stride_sample
from kuku.store import write_csv

FIELDS = ["slug", "title", "language", "region", "origin", "origin_evidence", "ip_type", "ai_generated", "ai_warning", "genre",
          "tropes", "content_type", "show_type", "episodes", "views", "duration_hours", "completion", "status",
          "is_premium", "monetization", "content_rating", "indian_context", "ip_source", "vo_type", "country_of_origin",
          "language_label", "alternate_languages", "labels", "published_on", "created_on", "updated_at",
          "sitemap_lastmod", "synopsis", "url", "kuku_id", "parsed_from"]


def splits(rows, field):
    c = Counter((r.get(field) or "Unknown") for r in rows)
    n = sum(c.values()) or 1
    return [(k, v, v / n) for k, v in c.most_common()]


def build_xlsx(path, shows, catalog, sampled_of):
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.sheet_view.showGridLines = False
    ws["A1"] = "KUKU TV (kukutv.app) content split"
    ws["A1"].font = Font(bold=True, size=14, name="Arial", color="1F3864")
    ws["A2"] = (f"Generated {now_ist()} IST | Shows analysed: {len(shows)} "
                f"(evenly spread sample of {sampled_of} shows in the sitemaps)" if len(shows) < sampled_of
                else f"Generated {now_ist()} IST | Shows analysed: {len(shows)} (full catalog)")
    ws["A2"].font = BODY_FONT
    ws["A3"] = ("Sources: AI = the site's own 'This content is AI-generated' warning; Indian/Non-Indian = page fields "
                "indianContext / ipSource / countryOfOrigin; Region = language (North: Hindi, Bhojpuri, Gujarati, Marathi, "
                "Haryanvi, Punjabi, Rajasthani; South: Tamil, Telugu, Kannada, Malayalam).")
    ws["A3"].font = Font(italic=True, size=9, name="Arial", color="595959")

    row, charts = 5, []
    for label, field in [("AI-generated vs Non-AI", "ai_generated"), ("Region (content supply)", "region"),
                         ("Indian vs Non-Indian", "origin"), ("Original vs Acquired", "ip_type"), ("By genre", "genre"), ("By language", "language"),
                         ("By content type", "content_type"), ("By release status", "completion")]:
        ws.cell(row=row, column=1, value=label).font = TITLE_FONT
        start = row + 1
        row = _write_table(ws, start, 1, ["Category", "Shows", "Share"], splits(shows, field), pct_cols=(2,)) + 1
        if field in ("region", "genre", "language", "ai_generated"):
            charts.append((label, start, row - 2))

    ns = Counter(r["region"] for r in shows if r.get("region") in ("North", "South"))
    if ns:
        ws.cell(row=row, column=1, value="North vs South only").font = TITLE_FONT
        tot = sum(ns.values())
        row = _write_table(ws, row + 1, 1, ["Region", "Shows", "Share"],
                           [(k, ns.get(k, 0), ns.get(k, 0) / tot) for k in ("North", "South")], pct_cols=(2,)) + 1

    for i, (label, start, end) in enumerate(charts):
        ch = BarChart()
        ch.type, ch.title, ch.legend, ch.height, ch.width = "bar", label, None, 7.5, 13
        ch.add_data(Reference(ws, min_col=2, min_row=start, max_row=end), titles_from_data=True)
        ch.set_categories(Reference(ws, min_col=1, min_row=start + 1, max_row=end))
        ws.add_chart(ch, f"F{5 + i * 16}")
    _autowidth(ws, 40)
    ws.column_dimensions["A"].width = 30

    # Upload frequency: from publish dates of the analysed shows, and sitemap lastmod across the whole catalog
    uf = wb.create_sheet("Upload Frequency")
    uf.sheet_view.showGridLines = False
    uf["A1"] = "Shows published per month (analysed shows)"
    uf["A1"].font = TITLE_FONT
    months = Counter(r["published_on"][:7] for r in shows if r.get("published_on"))
    end = _write_table(uf, 2, 1, ["Month", "Shows published"], sorted(months.items()))
    weeks = Counter()
    for r in shows:
        if r.get("published_on"):
            y, w, _ = date.fromisoformat(r["published_on"]).isocalendar()
            weeks[f"{y}-W{w:02d}"] += 1
    uf.cell(row=1, column=4, value="Shows published per ISO week").font = TITLE_FONT
    _write_table(uf, 2, 4, ["Week", "Shows published"], sorted(weeks.items())[-26:])
    uf.cell(row=1, column=7, value="Whole catalog: shows by sitemap last-updated date").font = TITLE_FONT
    lm = Counter(c["sitemap_lastmod"] for c in catalog if c.get("sitemap_lastmod"))
    _write_table(uf, 2, 7, ["Last updated", "Shows"], sorted(lm.items(), reverse=True)[:60])
    _autowidth(uf, 40)

    sh = wb.create_sheet("Shows")
    _write_table(sh, 1, 1, FIELDS, [[r.get(f, "") for f in FIELDS] for r in shows])
    sh.freeze_panes = "C2"
    sh.auto_filter.ref = f"A1:{chr(64 + min(26, len(FIELDS)))}{len(shows) + 1}"
    _autowidth(sh, 45)

    cs = wb.create_sheet("Catalog (sitemap)")
    _write_table(cs, 1, 1, ["slug", "url", "sitemap_lastmod"], [(c["slug"], c["url"], c["sitemap_lastmod"]) for c in catalog])
    cs.freeze_panes = "A2"
    _autowidth(cs, 70)
    wb.save(path)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--limit", type=int, default=50, help="shows to fetch (0 = all)")
    ap.add_argument("--delay", type=float, default=1.5, help="seconds between page requests")
    ap.add_argument("--out", default="output/sample", help="output folder")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    cfg = load_config()
    catalog = list_shows()
    print(f"Sitemaps list {len(catalog)} shows")
    picks = catalog if args.limit == 0 else stride_sample(catalog, args.limit)
    shows = crawl(picks, cfg["region_map"], delay=args.delay)

    out = ROOT / args.out
    out.mkdir(parents=True, exist_ok=True)
    tag = "full" if args.limit == 0 else f"sample_{len(shows)}"
    xlsx = out / f"kukutv_{tag}_{today_ist()}.xlsx"
    build_xlsx(xlsx, shows, catalog, len(catalog))
    write_csv(out / f"kukutv_{tag}_{today_ist()}.csv", shows, FIELDS)
    write_csv(out / f"kukutv_catalog_sitemap_{today_ist()}.csv", catalog, ["slug", "url", "sitemap_lastmod"])
    print(f"\nWrote {xlsx.relative_to(ROOT)}  ({len(shows)} shows)")


if __name__ == "__main__":
    main()
