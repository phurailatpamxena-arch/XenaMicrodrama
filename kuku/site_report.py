"""output/kukutv_report.xlsx (+ CSVs) from data/site/*.csv."""

from collections import Counter, defaultdict
from datetime import date

from openpyxl import Workbook
from openpyxl.chart import BarChart, LineChart, Reference
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from . import now_ist
from .config import ROOT
from .report import BODY_FONT, TITLE_FONT, _autowidth, _write_table
from .site_daily import DAILY, HISTORY, SHOWS, SHOW_FIELDS, live_fetched, normalise
from .store import read_csv, write_csv

OUT = ROOT / "output"
XLSX = OUT / "kukutv_report.xlsx"

DIMS = [
    ("AI-generated vs Non-AI", "ai_generated"),
    ("Region: North vs South content supply", "region"),
    ("Indian vs Non-Indian", "origin"),
    ("Original vs Acquired", "ip_type"),
    ("By genre", "genre"),
    ("By language", "language"),
    ("By content type", "content_type"),
    ("By release status", "completion"),
]


def _split(rows, field):
    c = Counter((r.get(field) or "Unknown") for r in rows)
    n = sum(c.values()) or 1
    return [(k, v, v / n) for k, v in c.most_common()]


def _iso_week(d):
    y, w, _ = date.fromisoformat(d).isocalendar()
    return f"{y}-W{w:02d}"


def build() -> str:
    shows = read_csv(SHOWS)
    normalise({s['slug']: s for s in shows})
    history = read_csv(HISTORY)
    daily = read_csv(DAILY)
    live = live_fetched(shows)
    on_site = [s for s in shows if s.get("on_site") == "yes"]
    OUT.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.sheet_view.showGridLines = False
    ws["A1"] = "KUKU TV (kukutv.app) content tracker"
    ws["A1"].font = Font(bold=True, size=14, name="Arial", color="1F3864")
    not_found = sum(1 for s in on_site if s.get("page_status") == "not_found")
    queued = sum(1 for s in on_site if not s.get("last_fetched"))
    ws["A2"] = (f"Generated {now_ist()} IST | In sitemap: {len(on_site)} | Live shows analysed: {len(live)} | "
                f"Listed but 'Show Not Found': {not_found}" + (f" | Still queued: {queued}" if queued else ""))
    ws["A2"].font = BODY_FONT
    ws["A3"] = ("AI = the site's 'This content is AI-generated' warning. Indian/Non-Indian = KUKU's indianContext score "
                "(>=60 Indian, <=40 Non-Indian, else Mixed). Region by language: North = Hindi, Bhojpuri, Gujarati, "
                "Marathi, Haryanvi, Punjabi, Rajasthani; South = Tamil, Telugu, Kannada, Malayalam.")
    ws["A3"].font = Font(italic=True, size=9, name="Arial", color="595959")

    row, charts, summary_rows = 5, [], []
    for label, field in DIMS:
        ws.cell(row=row, column=1, value=label).font = TITLE_FONT
        data = _split(live, field)
        summary_rows += [{"dimension": label, "category": k, "shows": v, "share": round(p, 4)} for k, v, p in data]
        start = row + 1
        row = _write_table(ws, start, 1, ["Category", "Shows", "Share"], data, pct_cols=(2,)) + 1
        if field in ("ai_generated", "region", "origin", "genre", "language"):
            charts.append((label, start, row - 2))
    ns = Counter(r["region"] for r in live if r.get("region") in ("North", "South"))
    if ns:
        ws.cell(row=row, column=1, value="North vs South only").font = TITLE_FONT
        tot = sum(ns.values())
        _write_table(ws, row + 1, 1, ["Region", "Shows", "Share"],
                     [(k, ns.get(k, 0), ns.get(k, 0) / tot) for k in ("North", "South")], pct_cols=(2,))
        summary_rows += [{"dimension": "North vs South only", "category": k, "shows": ns.get(k, 0),
                          "share": round(ns.get(k, 0) / tot, 4)} for k in ("North", "South")]
    for i, (label, start, end) in enumerate(charts):
        ch = BarChart()
        ch.type, ch.title, ch.legend, ch.height, ch.width = "bar", label, None, 7.5, 13
        ch.add_data(Reference(ws, min_col=2, min_row=start, max_row=min(end, start + 15)), titles_from_data=True)
        ch.set_categories(Reference(ws, min_col=1, min_row=start + 1, max_row=min(end, start + 15)))
        ws.add_chart(ch, f"F{5 + i * 16}")
    _autowidth(ws, 40)
    ws.column_dimensions["A"].width = 34

    # ---- Upload frequency ------------------------------------------------------
    uf = wb.create_sheet("Upload Frequency")
    uf.sheet_view.showGridLines = False
    months = Counter(r["published_on"][:7] for r in live if r.get("published_on"))
    weeks = Counter(_iso_week(r["published_on"]) for r in live if r.get("published_on"))
    uf["A1"] = "Shows published per month (site publish date)"
    uf["A1"].font = TITLE_FONT
    m_rows = sorted(months.items())
    m_end = _write_table(uf, 2, 1, ["Month", "Shows published"], m_rows)
    if m_rows:
        lc = LineChart()
        lc.title, lc.legend, lc.height, lc.width = "Shows published per month", None, 7.5, 16
        lc.add_data(Reference(uf, min_col=2, min_row=2, max_row=m_end - 1), titles_from_data=True)
        lc.set_categories(Reference(uf, min_col=1, min_row=3, max_row=m_end - 1))
        uf.add_chart(lc, "M2")
    uf.cell(row=1, column=4, value="Last 26 weeks").font = TITLE_FONT
    _write_table(uf, 2, 4, ["ISO week", "Shows published"], sorted(weeks.items())[-26:])

    # new shows detected + episodes added per day (from our own daily tracking)
    first_seen = Counter(r["first_seen"] for r in shows if r.get("first_seen"))
    by_slug = defaultdict(list)
    for h in history:
        try:
            by_slug[h["slug"]].append((h["date"], int(float(h["episodes"]))))
        except (ValueError, TypeError):
            pass
    eps_added = Counter()
    for pts in by_slug.values():
        pts.sort()
        for (_, a), (d1, b) in zip(pts, pts[1:]):
            if b > a:
                eps_added[d1] += b - a
    removed = Counter(r["removed_on"] for r in shows if r.get("removed_on"))
    days = sorted(set(first_seen) | set(eps_added) | set(removed))
    uf.cell(row=1, column=7, value="Daily tracking (first day = baseline)").font = TITLE_FONT
    _write_table(uf, 2, 7, ["Date", "New shows detected", "Episodes added", "Shows removed"],
                 [(d, first_seen.get(d, 0), eps_added.get(d, 0), removed.get(d, 0)) for d in days])
    _autowidth(uf, 30)

    # ---- Daily trend of splits ---------------------------------------------------
    tr = wb.create_sheet("Daily Trend")
    tr.sheet_view.showGridLines = False
    per_day = defaultdict(dict)
    for r in daily:
        per_day[r["date"]][(r["dimension"], r["category"])] = int(r["shows"])
    cols = [("region", "North"), ("region", "South"), ("ai_generated", "AI-generated"), ("origin", "Indian"),
            ("origin", "Non-Indian"), ("ip_type", "Acquired (licensed)")]
    trows = []
    for d in sorted(per_day):
        tot = per_day[d].get(("total", "live shows analysed"), 0) or 1
        vals = [per_day[d].get(c, 0) for c in cols]
        trows.append([d, tot] + vals + [v / tot for v in vals])
    heads = ["Date", "Shows analysed"] + [c[1] for c in cols] + [f"{c[1]} %" for c in cols]
    _write_table(tr, 1, 1, heads, trows, pct_cols=tuple(range(2 + len(cols), 2 + 2 * len(cols))))
    tr.freeze_panes = "B2"
    _autowidth(tr)

    # ---- Shows -------------------------------------------------------------------
    sh = wb.create_sheet("Shows")
    _write_table(sh, 1, 1, SHOW_FIELDS, [[r.get(f, "") for f in SHOW_FIELDS] for r in shows])
    sh.freeze_panes = "C2"
    sh.auto_filter.ref = f"A1:{get_column_letter(len(SHOW_FIELDS))}{len(shows) + 1}"
    _autowidth(sh, 40)

    wb.save(XLSX)
    write_csv(OUT / "kukutv_summary.csv", summary_rows, ["dimension", "category", "shows", "share"])
    return str(XLSX.relative_to(ROOT))
