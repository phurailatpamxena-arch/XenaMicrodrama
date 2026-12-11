import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.json"

DEFAULTS = {
    "app_package": "",
    "app_package_hints": ["kukutv", "kuku"],
    "app_start_wait_seconds": 8,
    "tabs_to_visit": [""],
    "max_vertical_scrolls": 60,
    "stop_after_scrolls_without_new": 5,
    "max_rails_per_screen": 6,
    "max_horizontal_swipes": 8,
    "open_details": True,
    "max_details_per_run": 400,
    "detail_wait_seconds": 2.5,
    "nav_stopwords": [],
    "region_map": {},
    "non_indian_languages": [],
}


def load_config(path: Path = CONFIG_PATH) -> dict:
    cfg = dict(DEFAULTS)
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        cfg.update({k: v for k, v in data.items() if not k.startswith("_")})
    cfg["nav_stopwords"] = [s.lower() for s in cfg["nav_stopwords"]]
    return cfg
