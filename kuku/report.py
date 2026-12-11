"""Build output/kuku_tv_report.xlsx and summary CSVs from the stored data."""

from collections import Counter, defaultdict
from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from . import now_ist
from .config import ROOT
from .store import CATALOG_FIELDS, HISTORY, SNAPSHOTS, WEB, read_csv, write_csv, CATALOG

OUT = ROOT / "output"
XLSX = OUT / "kuku_tv_report.xlsx"

HEAD_FILL = PatternFill("solid", fgColor="1F3864")
HEAD_FONT = Font(bold=True, color="FFFFFF", name="Arial", size=10)
TITLE_FONT = Font(bold=True, size=12, name="Arial", color="1F3864")
BODY_FONT = Font(name="Arial", size=10)
HAIR = Side(style="hair", color="BFBFBF")
BORDER = Border(left=HAIR, right=HAIR, top=HAIR, bottom=HAIR)

DIMENSIONS = [
    ("AI-generated vs Non-AI", "ai_generated"),
    ("Region split (North vs South supply)", "region"),
    ("Indian vs Non-Indian", "origin"),
    ("By genre", "primary_genre"),
    ("By language", "language"),
]


def split_table(rows: list[dict], field: str) -> list[tuple[str, int, float]]:
    c = Counter((r.get(field) or "Unknown") for r in rows)
    total = sum(c.values()) or 1
    return [(k, v, v / total) for k, v in c.most_common()]


def episode_deltas(history: list[dict]) -> tuple[dict, dict]:
    """Return (episodes_added_per_date, per_show_stats)."""
    by_show = defaultdict(list)
    for h in history:
        try:
            by_show[h["show_id"]].append((h["date"], int(float(h["episode_count"])), h["title"]))
        except (ValueError, TypeError):
            continue
    per_date = Counter()
    per_show = {}
    for sid, pts in by_show.items():
        pts.sort()
        added = 0
        for (d0, e0, _), (d1, e1, _) in zip(pts, pts[1:]):
            if e1 > e0:
                per_date[d1] += e1 - e0
                added += e1 - e0
        first_d, first_e, title = pts[0]
        last_d, last_e, _ = pts[-1]
        from datetime import date
        span = (date.fromisoformat(last_d) - date.fromisoformat(first_d)).days
        per_show[sid] = {
            "title": title, "first_observed": first_d, "episodes_then": first_e, "last_observed": last_d,
            "episodes_now": last_e, "episodes_added": added, "days_tracked": span,
            "avg_new_eps_per_day": round(added / span, 2) if span else "",
        }
    return dict(per_date), per_show


def _style_header(ws, row, ncols, col=1):
    for c in range(col, col + ncols):
        cell = ws.cell(row=row, column=c)
        cell.fill, cell.font, cell.border = HEAD_FILL, HEAD_FONT, BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _write_table(ws, top, left, headers, rows, pct_cols=()):
    for j, h in enumerate(headers):
        ws.cell(row=top, column=left + j, value=h)
    _style_header(ws, top, len(headers), left)
    for i, r in enumerate(rows, start=1):
        for j, v in enumerate(r):
            cell = ws.cell(row=top + i, column=left + j, value=v)
            cell.font, cell.border = BODY_FONT, BORDER
            if j in pct_cols:
                cell.number_format = "0.0%"
            if isinstance(v, (int, float)):
                cell.alignment = Alignment(horizontal="center")
    return top + len(rows) + 1


def _autowidth(ws, max_width=60):
    widths = {}
    for row in ws.iter_rows():
        for cell in row:
            if cell.value is not None:
                widths[cell.column] = max(widths.get(cell.column, 0), min(max_width, len(str(cell.value)) + 2))
    for col, w in widths.items():
        ws.column_dimensions[get_column_letter(col)].width = max(10, w)


def build_report() -> Path:
    catalog = read_csv(CATALOG)
    history = read_csv(HISTORY)
    snapshots = sorted(SNAPSHOTS.glob("*.csv")) if SNAPSHOTS.exists() else []
    latest = read_csv(snapshots[-1]) if snapshots else []
    OUT.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws.sheet_view.showGridLines = False
    ws["A1"] = "KUKU TV content tracker"
    ws["A1"].font = Font(bold=True, size=14, name="Arial", color="1F3864")
    ws["A2"] = f"Generated {now_ist()} IST  |  Titles in catalog: {len(catalog)}  |  Titles seen in latest scrape: {len(latest)}  |  Days tracked: {len(snapshots)}"
    ws["A2"].font = BODY_FONT
    ws["A3"] = "Splits are share of unique titles (content supply), all-time catalog and latest day side by side."
    ws["A3"].font = Font(italic=True, size=9, name="Arial", color="595959")

    summary_rows = []
    row = 5
    chart_specs = []
    for label, field in DIMENSIONS:
        ws.cell(row=row, column=1, value=label).font = TITLE_FONT
        row += 1
        all_t = split_table(catalog, field)
        day = dict((k, (v, p)) for k, v, p in split_table(latest, field))
        rows = []
        for k, v, p in all_t:
            dv, dp = day.get(k, (0, 0.0))
            rows.append((k, v, p, dv, dp))
            summary_rows.append({"dimension": label, "category": k, "titles_all_time": v, "share_all_time": round(p, 4),
                                 "titles_latest_day": dv, "share_latest_day": round(dp, 4)})
        start = row
        row = _write_table(ws, row, 1, ["Category", "Titles (all-time)", "Share", "Titles (latest day)", "Share"], rows, pct_cols=(2, 4))
        if field in ("region", "primary_genre", "language") and rows:
            chart_specs.append((label, start, row - 1))
        row += 1

    # North vs South only, as asked
    ns = Counter(r["region"] for r in catalog if r.get("region") in ("North", "South"))
    if ns:
        ws.cell(row=row, column=1, value="North vs South (only North/South language titles)").font = TITLE_FONT
        row += 1
        tot = sum(ns.values())
        row = _write_table(ws, row, 1, ["Region", "Titles", "Share"],
                           [(k, ns.get(k, 0), ns.get(k, 0) / tot) for k in ("North", "South")], pct_cols=(2,)) + 1

    for i, (label, start, end) in enumerate(chart_specs):
        ch = BarChart()
        ch.type = "bar"
        ch.title = label
        ch.style = 10
        ch.legend = None
        ch.add_data(Reference(ws, min_col=2, min_row=start, max_row=end), titles_from_data=True)
        ch.set_categories(Reference(ws, min_col=1, min_row=start + 1, max_row=end))
        ch.height, ch.width = 7.5, 14
        ws.add_chart(ch, f"H{5 + i * 16}")
    _autowidth(ws, 45)
    ws.column_dimensions["A"].width = 38

    # ---- Upload frequency ----------------------------------------------
    uf = wb.create_sheet("Upload Frequency")
    uf.sheet_view.showGridLines = False
    per_date_new = Counter(r["first_seen"] for r in catalog if r.get("first_seen"))
    eps_per_date, per_show = episode_deltas(history)
    dates = sorted(set(per_date_new) | set(eps_per_date))
    uf["A1"] = "New titles and new episodes detected per day"
    uf["A1"].font = TITLE_FONT
    uf["A2"] = ("Note: the first day counts every title as 'new' (baseline). New episodes = increase in a show's episode "
                "count versus the previous day it was seen.")
    uf["A2"].font = Font(italic=True, size=9, name="Arial", color="595959")
    cum = 0
    rows = []
    for d in dates:
        cum += per_date_new.get(d, 0)
        rows.append((d, per_date_new.get(d, 0), cum, eps_per_date.get(d, 0)))
    end = _write_table(uf, 4, 1, ["Date", "New titles", "Cumulative titles", "New episodes"], rows)

    # weekly roll-up
    weekly = defaultdict(lambda: [0, 0])
    from datetime import date as _date
    for d, n, _, e in rows:
        y, w, _ = _date.fromisoformat(d).isocalendar()
        weekly[f"{y}-W{w:02d}"][0] += n
        weekly[f"{y}-W{w:02d}"][1] += e
    _write_table(uf, 4, 6, ["ISO week", "New titles", "New episodes"], [(k, v[0], v[1]) for k, v in sorted(weekly.items())])

    top = end + 2
    uf.cell(row=top, column=1, value="Per-show upload pace").font = TITLE_FONT
    show_rows = sorted(per_show.values(), key=lambda s: (-(s["episodes_added"]), s["title"]))
    _write_table(uf, top + 1, 1, ["Title", "First observed", "Episodes then", "Last observed", "Episodes now",
                                  "Episodes added", "Days tracked", "Avg new eps/day"],
                 [(s["title"], s["first_observed"], s["episodes_then"], s["last_observed"], s["episodes_now"],
                   s["episodes_added"], s["days_tracked"], s["avg_new_eps_per_day"]) for s in show_rows])
    _autowidth(uf, 40)

    # ---- Daily trend of splits -----------------------------------------
    tr = wb.create_sheet("Daily Trend")
    tr.sheet_view.showGridLines = False
    trend_rows = []
    for p in snapshots:
        snap = read_csv(p)
        n = len(snap) or 1
        c_reg = Counter(r.get("region") for r in snap)
        c_ai = Counter(r.get("ai_generated") for r in snap)
        c_or = Counter(r.get("origin") for r in snap)
        trend_rows.append((p.stem, len(snap), c_reg["North"], c_reg["South"], c_reg["North"] / n, c_reg["South"] / n,
                           c_ai["AI-generated"], c_ai["AI-generated"] / n, c_or["Indian"], c_or["Non-Indian"], c_or["Non-Indian"] / n))
    _write_table(tr, 1, 1, ["Date", "Titles seen", "North", "South", "North %", "South %", "AI titles", "AI %",
                            "Indian", "Non-Indian", "Non-Indian %"], trend_rows, pct_cols=(4, 5, 7, 10))
    tr.freeze_panes = "B2"
    _autowidth(tr)

    # ---- Catalog --------------------------------------------------------
    cs = wb.create_sheet("Catalog")
    _write_table(cs, 1, 1, CATALOG_FIELDS, [[r.get(f, "") for f in CATALOG_FIELDS] for r in catalog])
    cs.freeze_panes = "C2"
    cs.auto_filter.ref = f"A1:{get_column_letter(len(CATALOG_FIELDS))}{max(1, len(catalog) + 1)}"
    _autowidth(cs, 40)

    # ---- Web popular strip (from GitHub Actions) ------------------------
    web_files = sorted(WEB.glob("*.csv")) if WEB.exists() else []
    if web_files:
        wsw = wb.create_sheet("Web Popular")
        rows = []
        for p in web_files:
            rows += [(r["date"], int(r["rank"]), r["title"], r["slug"]) for r in read_csv(p)]
        _write_table(wsw, 1, 1, ["Date", "Rank", "Title", "Slug"], rows)
        wsw.freeze_panes = "A2"
        _autowidth(wsw)

    wb.save(XLSX)
    write_csv(OUT / "summary_splits.csv", summary_rows,
              ["dimension", "category", "titles_all_time", "share_all_time", "titles_latest_day", "share_latest_day"])
    write_csv(OUT / "upload_frequency_daily.csv",
              [{"date": d, "new_titles": n, "cumulative_titles": c, "new_episodes": e} for d, n, c, e in rows_or_empty(dates, per_date_new, eps_per_date)],
              ["date", "new_titles", "cumulative_titles", "new_episodes"])
    return XLSX


def rows_or_empty(dates, per_date_new, eps_per_date):
    cum = 0
    for d in dates:
        cum += per_date_new.get(d, 0)
        yield d, per_date_new.get(d, 0), cum, eps_per_date.get(d, 0)
