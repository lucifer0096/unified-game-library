# Unified Game Library

One deduplicated library across Steam, Epic Games Store, GOG, EA, Legacy Games and Amazon Luna — with Prime Gaming claims tracked by where they actually redeemed.

## Why

Games end up scattered: bought on Steam, claimed free on Epic, redeemed from Prime Gaming onto GOG, sitting in Legacy Games, or available through Luna. This project brings them into one place to answer:

- What do I own, and where?
- What do I own twice?
- What have I never played?
- What should I play next with the time I have?
- What should I not buy again?

## Core model

Three things are kept separate:

- `platform` — where the copy lives (Steam, Epic, GOG, EA, Legacy Games, Amazon Luna)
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

## Ratings and attribution (v1)

Ratings are cached locally (`ratings_cache` table) and no live API calls are made on dashboard load. The default v1 workflow uses cached/local rating records you provide.

If you enable a live metadata/rating source later, confirm its API terms, key requirements, and attribution rules before use. Common candidates to evaluate (coverage/terms vary): Steam review score, Metacritic, OpenCritic, IGDB, RAWG. Do not store API keys in the repo; use environment variables.

Composite rating is normalised to 0-100 and always shown with source names and source count. A single-source (low-confidence) rating is visible so it cannot silently outrank a broadly reviewed title.

## Dashboard (v1)

Demo mode is the default (`data/demo_library.csv`). Real data loads only from local gitignored paths (`data/private/library.db` or `UGL_DB_PATH`). No network calls.

Run:

```bash
pip install streamlit
PYTHONPATH=src streamlit run app.py
```

Screenshots (demo mode):

![Dashboard desktop](docs/assets/ugl-home.png)

![Dashboard mobile](docs/assets/ugl-home-mobile.png)
