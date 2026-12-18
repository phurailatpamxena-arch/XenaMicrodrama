"""output/microdrama_master_report.xlsx: all platforms side by side, from each platform's stored data."""

from collections import Counter, defaultdict

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from . import now_ist
from .config import ROOT
from .report import BODY_FONT, TITLE_FONT, _autowidth, _write_table
from .store import read_csv, write_csv

OUT = ROOT / "output"
XLSX = OUT / "microdrama_master_report.xlsx"
DATA = ROOT / "data"

UNIFIED = ["platform", "show_id", "title", "language", "region", "origin", "ai_generated", "genre", "episodes",
           "published", "first_seen", "on_site", "url"]


from .site_daily import live_fetched, normalise


def load_platforms() -> dict[str, list[dict]]:
    out = {}
    kuku = read_csv(DATA / "site" / "shows.csv")
    normalise({r["slug"]: r for r in kuku})
    if kuku:
        out["KukuTV"] = [{
            "platform": "KukuTV", "show_id": r["slug"], "title": r["title"], "language": r["language"],
            "region": r["region"], "origin": r["origin"], "ai_generated": r["ai_generated"], "genre": r["genre"],
            "episodes": r["episodes"], "published": r["published_on"], "first_seen": r["first_seen"],
            "on_site": r["on_site"], "url": r["url"],
        } for r in live_fetched(kuku)]
    for name, folder in (("Storizz", "storizz"), ("FreeDrama", "freedrama")):
        rows = read_csv(DATA / folder / "shows.csv")
        if rows:
            out[name] = [{
                "platform": name, "show_id": r["slug"], "title": r["title"], "language": r["language"],
                "region": r["region"], "origin": r["origin"], "ai_generated": r["ai_generated"], "genre": r["genre"],
                "episodes": r["episodes"], "published": r["published_on"], "first_seen": r["first_seen"],
                "on_site": r["on_site"], "url": r["url"],
            } for r in live_fetched(rows)]
    qt = read_csv(DATA / "quicktv" / "shows.csv")
    if qt:
        out["QuickTV"] = [{
            "platform": "QuickTV", "show_id": r["show_id"], "title": r["title"], "language": r["language"],
            "region": r["region"], "origin": r["origin"], "ai_generated": r["ai_generated"], "genre": r["genre"],
            "episodes": r["episodes"], "published": r["released"], "first_seen": r["first_seen"],
            "on_site": r["on_site"], "url": r["url"],
        } for r in qt if r.get("on_site") == "yes"]
    st = read_csv(DATA / "storytv" / "shows.csv")
    if st:
        out["Story TV"] = [dict({k: r.get(k, "") for k in UNIFIED}, platform="Story TV") for r in st if r.get("on_site", "yes") == "yes"]
    return out


def _compare(ws, row, label, field, platforms, top=None):
    ws.cell(row=row, column=1, value=label).font = TITLE_FONT
    counts = {p: Counter((r.get(field) or "Unknown") for r in rows) for p, rows in platforms.items()}
    totals = {p: sum(c.values()) or 1 for p, c in counts.items()}
    cats = Counter()
    for c in counts.values():
        cats.update(c)
    cat_list = [k for k, _ in cats.most_common(top)]
    heads = ["Category"] + [f"{p} shows" for p in platforms] + [f"{p} share" for p in platforms]
    rows = [[k] + [counts[p].get(k, 0) for p in platforms] + [counts[p].get(k, 0) / totals[p] for p in platforms]
            for k in cat_list]
    n = len(platforms)
    return _write_table(ws, row + 1, 1, heads, rows, pct_cols=tuple(range(1 + n, 1 + 2 * n))) + 1, \
        [{"dimension": label, "category": r[0], **{f"{p}_shows": r[1 + i] for i, p in enumerate(platforms)},
          **{f"{p}_share": round(r[1 + n + i], 4) for i, p in enumerate(platforms)}} for r in rows]


def build() -> str:
    platforms = load_platforms()
    OUT.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = "Comparison"
    ws.sheet_view.showGridLines = False
    ws["A1"] = "Microdrama platforms: content supply comparison"
    ws["A1"].font = Font(bold=True, size=14, name="Arial", color="1F3864")
    ws["A2"] = f"Generated {now_ist()} IST | " + " | ".join(f"{p}: {len(r)} shows" for p, r in platforms.items())
    ws["A2"].font = BODY_FONT
    ws["A3"] = ("Region by language (North: Hindi, Bhojpuri, Gujarati, Marathi, Haryanvi, Punjabi, Rajasthani; South: Tamil, "
                "Telugu, Kannada, Malayalam). AI = platform's own AI label. Indian/Non-Indian: KukuTV indianContext score; "
                "QuickTV dubbed or international-language titles = Non-Indian.")
    ws["A3"].font = Font(italic=True, size=9, name="Arial", color="595959")

    summary = []
    row = 5
    for label, field, top in [("AI-generated vs Non-AI", "ai_generated", None), ("Region (content supply)", "region", None),
                              ("Indian vs Non-Indian", "origin", None), ("By language", "language", None),
                              ("By genre (top 20)", "genre", 20)]:
        row, rows = _compare(ws, row, label, field, platforms, top)
        summary += rows
    ns = {p: [r for r in rs if r.get("region") in ("North", "South")] for p, rs in platforms.items()}
    row, rows = _compare(ws, row, "North vs South only", "region", ns)
    summary += rows
    _autowidth(ws, 34)
    ws.column_dimensions["A"].width = 30

    # Upload frequency: titles published per month per platform
    uf = wb.create_sheet("Upload Frequency")
    uf.sheet_view.showGridLines = False
    uf["A1"] = "Shows published per month (platform release date)"
    uf["A1"].font = TITLE_FONT
    months = defaultdict(Counter)
    for p, rs in platforms.items():
        for r in rs:
            if r.get("published"):
                months[r["published"][:7]][p] += 1
    end = _write_table(uf, 2, 1, ["Month"] + list(platforms),
                       [[m] + [months[m].get(p, 0) for p in platforms] for m in sorted(months)])
    uf.cell(row=1, column=len(platforms) + 3, value="New shows detected per day (tracking start = baseline)").font = TITLE_FONT
    fs = defaultdict(Counter)
    for p, rs in platforms.items():
        for r in rs:
            fs[r.get("first_seen", "")][p] += 1
    _write_table(uf, 2, len(platforms) + 3, ["Date"] + list(platforms),
                 [[d] + [fs[d].get(p, 0) for p in platforms] for d in sorted(fs) if d])
    _autowidth(uf, 20)

    # Daily trend from each platform's daily_splits
    tr = wb.create_sheet("Daily Trend")
    tr.sheet_view.showGridLines = False
    trows = []
    for p, path in [("KukuTV", DATA / "site" / "daily_splits.csv"), ("QuickTV", DATA / "quicktv" / "daily_splits.csv"),
                    ("Story TV", DATA / "storytv" / "daily_splits.csv")]:
        per = defaultdict(dict)
        for r in read_csv(path):
            per[r["date"]][(r["dimension"], r["category"])] = int(r["shows"])
        for d in sorted(per):
            tot = per[d].get(("total", "live shows analysed"), 0) or 1
            v = [per[d].get(("region", "North"), 0), per[d].get(("region", "South"), 0),
                 per[d].get(("ai_generated", "AI-generated"), 0), per[d].get(("origin", "Non-Indian"), 0)]
            trows.append([d, p, tot] + v + [x / tot for x in v])
    _write_table(tr, 1, 1, ["Date", "Platform", "Shows", "North", "South", "AI", "Non-Indian",
                            "North %", "South %", "AI %", "Non-Indian %"], trows, pct_cols=(7, 8, 9, 10))
    tr.freeze_panes = "C2"
    _autowidth(tr)

    al = wb.create_sheet("All Shows")
    all_rows = [r for rs in platforms.values() for r in rs]
    _write_table(al, 1, 1, UNIFIED, [[r.get(f, "") for f in UNIFIED] for r in all_rows])
    al.freeze_panes = "C2"
    al.auto_filter.ref = f"A1:{get_column_letter(len(UNIFIED))}{len(all_rows) + 1}"
    _autowidth(al, 40)

    wb.save(XLSX)
    keys = ["dimension", "category"] + [f"{p}_shows" for p in platforms] + [f"{p}_share" for p in platforms]
    write_csv(OUT / "microdrama_master_summary.csv", summary, keys)
    return str(XLSX.relative_to(ROOT))
