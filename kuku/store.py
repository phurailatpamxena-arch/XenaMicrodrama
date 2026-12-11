"""CSV storage: master catalog (one row per show), daily snapshots and the episode-count history."""

import csv
from pathlib import Path

from .config import ROOT

DATA = ROOT / "data"
CATALOG = DATA / "catalog.csv"
HISTORY = DATA / "episode_history.csv"
SNAPSHOTS = DATA / "snapshots"
WEB = DATA / "web_popular"

CATALOG_FIELDS = [
    "show_id", "title", "language", "language_source", "region", "origin", "origin_confidence", "origin_evidence",
    "ai_generated", "ai_evidence", "primary_genre", "genres", "genre_source", "episode_count", "first_seen",
    "last_seen", "days_seen", "sections", "badges", "app_tags", "release_dates_seen", "description", "source",
]
HISTORY_FIELDS = ["date", "show_id", "title", "episode_count"]


def read_csv(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def write_csv(path: Path, rows: list[dict], fields: list[str]):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def _merge_list(old: str, new: str) -> str:
    items = [s for s in (old or "").split("; ") if s]
    for s in (new or "").split("; "):
        if s and s not in items:
            items.append(s)
    return "; ".join(items)


def merge_into_catalog(classified: list[dict], date: str) -> tuple[list[dict], list[dict]]:
    """Merge today's classified shows into the master catalog. Returns (catalog_rows, newly_seen_rows)."""
    catalog = {r["show_id"]: r for r in read_csv(CATALOG)}
    new_rows = []
    for row in classified:
        old = catalog.get(row["show_id"])
        if old is None:
            merged = dict(row, first_seen=date, last_seen=date, days_seen=1)
            new_rows.append(merged)
        else:
            merged = dict(old)
            for k, v in row.items():
                if k in ("sections", "badges", "app_tags", "release_dates_seen", "genres", "source"):
                    merged[k] = _merge_list(old.get(k, ""), v)
                elif v not in ("", None):
                    # keep stronger evidence: don't let a heuristic overwrite an app label
                    if k == "language" and old.get("language_source") == "app_label" and row["language_source"] != "app_label":
                        continue
                    if k in ("language_source", "region") and old.get("language_source") == "app_label" and row["language_source"] != "app_label":
                        continue
                    if k == "ai_generated" and old.get("ai_generated") == "AI-generated":
                        continue
                    merged[k] = v
            if old.get("last_seen") != date:
                merged["days_seen"] = int(old.get("days_seen") or 0) + 1
            merged["last_seen"] = date
        catalog[row["show_id"]] = merged
    rows = sorted(catalog.values(), key=lambda r: (r.get("first_seen", ""), r.get("title", "")))
    write_csv(CATALOG, rows, CATALOG_FIELDS)
    return rows, new_rows


def append_history(classified: list[dict], date: str):
    hist = [r for r in read_csv(HISTORY) if r["date"] != date]  # idempotent re-runs
    for row in classified:
        if row.get("episode_count") not in ("", None):
            hist.append({"date": date, "show_id": row["show_id"], "title": row["title"], "episode_count": row["episode_count"]})
    hist.sort(key=lambda r: (r["date"], r["show_id"]))
    write_csv(HISTORY, hist, HISTORY_FIELDS)


def write_snapshot(classified: list[dict], date: str):
    write_csv(SNAPSHOTS / f"{date}.csv", classified, [f for f in CATALOG_FIELDS if f not in ("first_seen", "last_seen", "days_seen")])
