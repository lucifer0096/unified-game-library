# Unified Game Library - Project Plan

## Goal

Build one deduplicated game library across Steam, Epic Games Store, GOG, EA, Legacy Games and Amazon Luna, with Prime Gaming claims tracked by where they redeemed.

## Core model

- `platform`: where the copy lives (Steam, Epic, GOG, EA, Legacy Games, Amazon Luna).
- `acquisition_source`: how it was obtained (purchase, epic_free_claim, prime_gaming, gog_giveaway, bundle).
- `status`: owned, subscription_access, unredeemed_code, or wishlist.

A Prime Gaming game redeemed on Epic or GOG is one Epic/GOG copy sourced from Prime Gaming, not an extra Amazon copy. Luna subscription titles are access, not ownership, unless purchased.

## Planned work (Muse issues)

1. Scaffold data model, demo data and CSV importer (SQLite/DuckDB schema; acquired_date + date_source + date_confidence).
2. Steam importer via official Web API (env vars only; snapshot playtime; no fake zeros for private profiles).
3. Epic/GOG/EA/Legacy/Luna/Prime import formats (user-supplied exports/receipts; Prime maps to redeemed platform; no credential scraping).
4. Title normalisation, matching and duplicate detection (confidence score; review queue below threshold; no wrong auto-merge).
5. Ratings enrichment and best-games-owned rankings (normalised 0-100 with provenance; cached; source terms documented).
6. Streamlit dashboard v1 (added timeline, playtime, best owned, library/duplicates; demo default; no network on load).
7. Backlog picker: what to play next (time/genre/platform/min rating; score breakdown; missing length lowers confidence).

## Privacy and safety

- Demo data only in the repo. Real library data, account IDs, emails, store passwords and API keys stay out of git.
- Official APIs and user exports only. No credential scraping.
