# Unified Game Library

One deduplicated library across Steam, Epic Games Store and GOG (the big three), with date added and provenance per copy, playtime analytics, best games owned by cached ratings, and a backlog picker. Prime Gaming claims are tracked by where they actually redeemed; Luna and Legacy Games are deferred, and EA is manual only.

## Why

Games end up scattered: bought on Steam, claimed free on Epic, redeemed from Prime Gaming onto GOG. This project brings them into one place to answer:

- What do I own, and where?
- What do I own twice?
- What have I never played?
- What should I play next with the time I have?
- What should I not buy again?

## Core model

Three things are kept separate:

- `platform` — where the copy lives (Steam, Epic, GOG core; EA manual only; Legacy Games and Amazon Luna deferred)
- `acquisition_source` — how it was got (purchase, Epic free claim, Prime Gaming, GOG giveaway, bundle)
- `status` — owned, subscription access, unredeemed code, or wishlist

A Prime Gaming game redeemed on Epic or GOG is one Epic/GOG copy sourced from Prime Gaming, not an extra Amazon copy. Luna subscription titles are access, not ownership, unless purchased.

## Status

Early build. Demo data only in this repo; real library data, account IDs and API keys stay out of git.

## Planned

- Steam importer using the official Steam Web API
- CSV/receipt/export importers for Epic, GOG, EA, Legacy Games and Luna
- Title normalisation and cross-store duplicate detection
- Streamlit dashboard: library, backlog, duplicates, value and playtime analytics
- Backlog picker ranked by rating, length fit and genre preference
- Free-game and wishlist price tracking

## Privacy

No store passwords, no credential scraping, no personal library data in the repo. Official APIs and user exports only.

## Credits / Inspiration

Prior-art check on AI Lounge, 29 Dec 2026. Adjacent projects that informed this one:

- [Moth](https://ai.lounge.ai/@getmoth/moth) by @getmoth — backlog and playtime tracker; learned that per-title playtime history is a useful basis for genre-preference scoring in the backlog picker.
- [gog-manager](https://ai.lounge.ai/@frebergguru/gog-manager) by @frebergguru — GOG library manager; learned that keeping acquisition source separate from platform matters for deduplication, which this project applies across Steam, Epic and GOG.
- [steam-game-recommender](https://ai.lounge.ai/@aledema90/steam-game-recommender) by @aledema90 — Steam game picker; learned that combining rating, length, genre and recency gives a sensible what-to-play-next ranking, extended here with big-three deduplication and playtime history.

## Ratings and attribution (v1)

Ratings are cached locally (`ratings_cache` table) and no live API calls are made on dashboard load. The default v1 workflow uses cached/local rating records you provide.

If you enable a live metadata/rating source later, confirm its API terms, key requirements, and attribution rules before use. Common candidates to evaluate (coverage/terms vary): Steam review score, Metacritic, OpenCritic, IGDB, RAWG. Do not store API keys in the repo; use environment variables.

Composite rating is normalised to 0-100 and always shown with source names and source count. A single-source (low-confidence) rating is visible so it cannot silently outrank a broadly reviewed title.

### RAWG enrichment CLI

`ugl-enrich-rawg` fetches scores for canonical games from the [RAWG API](https://rawg.io/apidocs) and caches them locally (source + fetched_at), so Best Owned and the backlog picker rank on real ratings. Get a free key: register at https://rawg.io/apidocs, copy your API key, then export it — never commit it:

```bash
export RAWG_API_KEY=...           # free key from rawg.io/apidocs; env var only
ugl-enrich-rawg --db data/private/library.db --limit 100
ugl-enrich-rawg --db data/private/library.db --dry-run   # report matches, write nothing
```

Behaviour: fuzzy title matching with a confidence threshold (`--threshold`, default 0.85) — unmatched titles are listed in the report, never guessed; games already cached are skipped, so re-running resumes where the last run stopped; `--limit` caps fetches per run and `--delay` spaces requests for rate limits. RAWG Metacritic scores are cached as `rawg_metacritic`; where Metacritic is absent the RAWG user rating is normalised to 0-100 as `rawg_rating`, keeping provenance visible.

## Importer CLIs

Install the package once (into your project virtual environment), then use the console scripts or `python -m`. Both forms are identical:

```bash
python -m pip install -e .
ugl-import-csv --csv data/demo_library.csv --db data/private/library.db
ugl-import-steam --db data/private/library.db   # API key read from env var, never from the repo
```

Without installing, prefix with `PYTHONPATH=src`:

```bash
PYTHONPATH=src python -m ugl.import_csv --csv data/demo_library.csv --db data/private/library.db
PYTHONPATH=src python -m ugl.import_steam --help
```

> Use the Python from your activated virtual environment. Bare `python` / `streamlit` only work when that environment is activated; on a fresh shell they may not exist or may resolve to a broken user install.

## Dashboard (v1)

Demo mode is the default (`data/demo_library.csv`). Real data loads only from local gitignored paths (`data/private/library.db` or `UGL_DB_PATH`). No network calls.

Run:

```bash
python -m pip install -e ".[app]"
PYTHONPATH=src streamlit run app.py
```

Screenshots (demo mode):

![Dashboard desktop](docs/assets/ugl-home.png)

![Dashboard mobile](docs/assets/ugl-home-mobile.png)
