# KUKU TV content tracker

## Master daily scrape: all platforms, 9 PM IST (GitHub Actions)

`.github/workflows/master-daily-scrape.yml` runs `master_scrape.py` every day at 21:00 IST and commits the results to this repo:

| Platform | Source | Per run |
|---|---|---|
| **QuickTV** | `quicktvdramas.in/api/catalogue`, the full catalogue in one request | all ~550 series |
| **KukuTV** | the kukufm.com "Popular on Kuku TV" strip, plus kukutv.app sitemaps and show pages | new/updated/stale shows, capped at 2,500 pages |
| **Story TV** | no public web catalogue (storytv.asia is a landing page), so it needs the phone scraper | picked up from `data/storytv/shows.csv` if present |

**Main output:** `output/microdrama_master_report.xlsx`. It has these sheets:
- **Comparison:** each split, with platforms side by side.
- **Upload Frequency:** shows published per month, and new shows detected per day.
- **Daily Trend:** each platform's split shares over time.
- **All Shows:** every show from every platform.

Each platform also has its own data under `data/<platform>/`, and KukuTV has a detailed report at `output/kukutv_report.xlsx`.

To run it by hand: Actions tab → *Master daily microdrama scrape* → *Run workflow*. Or locally: `python master_scrape.py`.

KukuTV note: about 20–30% of the URLs in kukutv.app's sitemaps open a "Show Not Found" page. Those are counted separately and left out of the splits.


## Daily kukutv.app scrape (runs in GitHub, no phone needed)

This is the KukuTV step of the master job:

1. It reads kukutv.app's sitemaps (all ~4,900 shows, with last-updated dates).
2. It fetches show pages 1.2 s apart, up to 2,500 pages or 4 hours per run. Order: shows never fetched, then shows the site has updated, then shows not refreshed for 7+ days. The first full pass therefore takes about 2 days; after that, mostly new or updated shows are fetched.
3. It reads each show's own page data: language, genre, tropes, the "This content is AI-generated" warning, KUKU's `indianContext` score, original vs acquired, publish date, episode and view counts. Cast, crew and creator names are not collected.
4. It commits these files:
   - `data/site/shows.csv`: one row per show, with first-seen and removed dates.
   - `data/site/episode_history.csv`: a row each time a show's episode count changes.
   - `data/site/daily_splits.csv`: the split counts for each day.
   - `output/kukutv_report.xlsx`: Summary splits with charts, Upload Frequency, Daily Trend and all Shows.

To run it by hand, open the repo's *Actions* tab → *Daily kukutv.app scrape* → *Run workflow*.
To run it locally: `python run_site_daily.py --max-pages 20`. For a one-off sample file: `python scrape_site.py --limit 50`.

Note: kukutv.app's robots.txt asks generic crawlers not to fetch show pages (only the sitemaps are allowed),
so the crawl is deliberately slow and capped.

## Phone app scrape (optional, laptop)

Scrapes the **KUKU TV Android app** every day from your laptop: it reads the app's screens over USB/Wi-Fi with
ADB, classifies every title, and pushes an Excel report and CSVs to this GitHub repo.

KUKU TV has no public web catalog. kukutv.com is a parked domain, and kukufm.com shows only a ~20-title
"Popular on Kuku TV" strip. So the full catalog is read from the app on your phone. A GitHub Actions cron job
also snapshots that public strip every day as a "what's being promoted" ranking.

## What it measures

| Split | How it is decided |
|---|---|
| **AI-generated vs non-AI** | An "AI" / "AI Generated" badge, tag or description in the app. Titles without a label count as *Non-AI (not labelled AI)*. KUKU doesn't label everything, so treat the AI share as a floor. |
| **North vs South** (content-supply proxy) | By language. **North** = Hindi, Bhojpuri, Gujarati, Marathi (+ Punjabi, Haryanvi, Rajasthani). **South** = Tamil, Telugu, Kannada, Malayalam. East and international are shown separately. Edit `region_map` in `config.json`. |
| **Indian vs non-Indian** | Foreign language, or a "Dubbed"/Korean/Chinese tag → non-Indian. Otherwise Indian-language titles → Indian. English titles use trope/marker words (e.g. *Duke, Lycan, Billionaire* vs *Sindoor, Thakur, Gaon*), with a confidence column. |
| **Genre** | The app's own genre tags first, then rail headings (e.g. "Romance"), then title/description keywords. |
| **Language** | The app's language label first, then script (Devanagari, Tamil, Telugu…), rail headings, then title words (Hinglish, Telugu/Tamil words, Spanish). |
| **Upload frequency** | New titles first seen per day/week, plus new episodes per day (each show's episode count compared with the day before). Also per-show pace. |

Every row keeps its *evidence/source* columns (`language_source`, `origin_evidence`, `ai_evidence`, `genre_source`),
so you can audit and tune the rules in `kuku/classify.py`.

## Output (committed to GitHub daily)

- `output/kuku_tv_report.xlsx`, with these sheets:
  - **Summary**: every split, all-time and latest day, with charts.
  - **Upload Frequency**: daily and weekly counts, plus per-show pace.
  - **Daily Trend**: North/South %, AI %, Non-Indian % per day.
  - **Catalog**: one row per show.
  - **Web Popular**: the daily ranking of the public strip.
- `output/summary_splits.csv`, `output/upload_frequency_daily.csv`
- `data/catalog.csv` (master), `data/episode_history.csv`, `data/snapshots/<date>.csv`, `data/web_popular/<date>.csv`

Open the xlsx in Google Sheets with *File → Import*, or open it in Excel.

## One-time setup (Windows laptop)

1. **Tools**

   ```powershell
   winget install Git.Git
   winget install Google.PlatformTools
   winget install Genymobile.scrcpy
   python -m pip install -r requirements.txt
   ```

   Open a new terminal afterwards so `git` and `adb` are on PATH. scrcpy is only for watching the phone on the laptop.
2. **Phone**: Settings → About phone → tap *Build number* 7× → Developer options → turn on **USB debugging**.
   Plug in by USB, run `adb devices`, and tap **Allow** on the phone (tick "Always allow").
   For cable-free runs, use Developer options → *Wireless debugging* → `adb pair <ip:port>` then `adb connect <ip:port>`.
3. **Mirror the screen** (optional): `.\mirror_phone.ps1`
4. **Connect this folder to GitHub**:

   ```powershell
   git init -b main
   git remote add origin https://github.com/phurailatpamxena-arch/XenaMicrodrama.git
   git add .
   git commit -m "KUKU TV tracker"
   git push -u origin main
   ```

## Calibrating to your phone (do this once)

The app's layout isn't public, so check that the parser reads it correctly:

1. Open KUKU TV on the phone, on the home feed (pause any autoplaying video).
2. Run `python run_daily.py --dump`. It saves `debug/dump/screen.xml` + `screen.png` and prints the show cards it found.
3. Open a show page and run `--dump` again. Check that it reports the episode count, language and tags.
4. Adjust `config.json` if needed:
   - `app_package`: set it if auto-detect fails; `--dump` lists candidates.
   - `tabs_to_visit`: e.g. `["", "Explore"]` to also crawl other tabs by their on-screen label.
   - `nav_stopwords`: on-screen words that aren't show titles.
   - The crawl limits.

If cards or details come out wrong, send `screen.xml` to whoever maintains this, and the rules in `kuku/ui.py` can be tuned to it.

## Daily run

```powershell
python run_daily.py --source both
```

Useful flags: `--no-push` (local only), `--no-details` (faster, no episode counts), `--debug` (save every screen), `--report-only`.

Schedule it on the laptop:

```powershell
powershell -ExecutionPolicy Bypass -File .\schedule_task.ps1 -Time 10:00
```

At that time the laptop must be on and logged in, with the phone connected (USB or wireless debugging) and **unlocked**
(or screen lock set to None/Swipe). Logs go to `logs/`.

**GitHub Actions** (`.github/workflows/daily-web-strip.yml`) runs at 09:00 IST and commits the public web strip.
You can also run it by hand from the repo's *Actions* tab. GitHub's servers can't reach your phone, which is why the
app scrape runs on the laptop.

## Notes

- Automated reading of the app may go against KUKU's terms of service. Use it for internal research, at a gentle pace (the defaults pause between actions).
- Region is a **content-supply** split (which languages titles are made in), not a measure of where users are.
- Tests: `python -m unittest -v tests.test_pipeline`
