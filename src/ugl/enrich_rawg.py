"""Ratings enrichment from RAWG (issue #10).

Fetches a score for each canonical game from the RAWG API and caches it via
``ratings.cache_rating`` (source + fetched_at), so best_owned / best_unplayed /
hidden_gems / pick_backlog rank on real signal instead of ties.

- API key comes from an environment variable only (default ``RAWG_API_KEY``);
  it is never stored in the repo or the database.
- Title matching is fuzzy (``matching.similarity``) with a confidence
  threshold. Titles below the threshold are reported as unmatched -- no
  score is ever guessed for them.
- Resumable: games that already have a cached rating are skipped.
- Rate-limit friendly: a small delay between requests, ``--limit`` caps how
  many new games are fetched per run.

RAWG search results carry ``metacritic`` (0-100) and ``rating`` (0-5 user
average). Metacritic is cached as source ``rawg_metacritic``; when it is
absent the user rating is normalised to 0-100 and cached as
``rawg_rating`` so provenance stays visible in the composite.

Run with:
    ugl-enrich-rawg [--db PATH] [--limit N] [--dry-run] [--threshold 0.85]
    python -m ugl.enrich_rawg --help
"""

from __future__ import annotations

import argparse
import json
import os
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .matching import similarity
from .ratings import cache_rating, ensure_ratings_table

RAWG_GAMES_URL = "https://api.rawg.io/api/games"
SOURCE_METACRITIC = "rawg_metacritic"
SOURCE_RATING = "rawg_rating"


class RawgClient:
    """Thin RAWG search client (stdlib only, no extra dependencies)."""

    def __init__(self, api_key: str, *, timeout: float = 30.0):
        if not api_key:
            raise ValueError("RAWG API key is empty")
        self._api_key = api_key
        self._timeout = timeout

    def search(self, title: str, *, page_size: int = 5) -> list[dict]:
        params = urllib.parse.urlencode({"key": self._api_key, "search": title, "page_size": page_size})
        req = urllib.request.Request(f"{RAWG_GAMES_URL}?{params}", headers={"User-Agent": "unified-game-library/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:  # noqa: S310 (fixed https host)
                payload = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise RuntimeError(
                f"RAWG request failed for {title!r}: HTTP {e.code}. "
                "Check RAWG_API_KEY and rate limits, then re-run (already-cached games are skipped)."
            ) from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"RAWG request failed for {title!r}: {e.reason}") from e
        return list(payload.get("results") or [])


def score_from_rawg_result(result: dict) -> tuple[str, float] | None:
    """(source, score_0_100) for a RAWG search result, or None if it has no score."""
    metacritic = result.get("metacritic")
    if metacritic is not None:
        return SOURCE_METACRITIC, float(metacritic)
    rating = result.get("rating")
    if rating is not None:
        return SOURCE_RATING, round(float(rating) * 20.0, 1)
    return None


def best_match(title: str, results: list[dict], threshold: float = 0.85) -> tuple[dict, float] | None:
    """Highest-similarity result at/above threshold, else None (never guess)."""
    best = None
    best_score = -1.0
    for result in results:
        name = result.get("name") or ""
        score = similarity(title, name)
        if score > best_score:
            best, best_score = result, score
    if best is not None and best_score >= threshold:
        return best, best_score
    return None


def _canonical_games(db_path) -> list[tuple[int, str]]:
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute("SELECT id, title FROM canonical_games ORDER BY title").fetchall()
    except sqlite3.OperationalError as e:
        raise RuntimeError(f"canonical_games table not found in {db_path} -- import a library first") from e
    finally:
        conn.close()
    return [(int(r[0]), str(r[1])) for r in rows]


def _already_cached_ids(db_path) -> set[int]:
    ensure_ratings_table(db_path)
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute("SELECT DISTINCT canonical_game_id FROM ratings_cache").fetchall()
    finally:
        conn.close()
    return {int(r[0]) for r in rows}


def enrich_ratings(
    db_path,
    *,
    client=None,
    api_key_env: str = "RAWG_API_KEY",
    limit: int | None = None,
    dry_run: bool = False,
    threshold: float = 0.85,
    delay: float = 0.1,
) -> dict:
    """Fetch + cache RAWG ratings for canonical games missing one.

    Returns a report dict. With ``dry_run=True`` searches/matching still run
    but nothing is written. ``limit`` caps new games fetched this run.
    """
    if client is None:
        api_key = os.environ.get(api_key_env)
        if not api_key:
            raise RuntimeError(
                f"{api_key_env} is not set. Get a free RAWG key at https://rawg.io/apidocs "
                f"and export {api_key_env}=... (never commit the key)."
            )
        client = RawgClient(api_key)

    games = _canonical_games(db_path)
    cached = _already_cached_ids(db_path)
    report = {
        "total_games": len(games),
        "already_cached": 0,
        "considered": 0,
        "enriched": 0,
        "dry_run": bool(dry_run),
        "unmatched": [],
        "no_score": [],
    }
    for game_id, title in games:
        if game_id in cached:
            report["already_cached"] += 1
            continue
        if limit is not None and report["considered"] >= limit:
            break
        report["considered"] += 1
        results = client.search(title)
        if delay:
            time.sleep(delay)
        match = best_match(title, results, threshold=threshold)
        if match is None:
            report["unmatched"].append(title)
            continue
        result, confidence = match
        scored = score_from_rawg_result(result)
        if scored is None:
            report["no_score"].append(title)
            continue
        source, score = scored
        if not dry_run:
            cache_rating(
                db_path,
                game_id,
                source,
                score,
                meta={"rawg_id": result.get("id"), "rawg_name": result.get("name"), "match_confidence": round(confidence, 3)},
            )
        report["enriched"] += 1
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Enrich cached game ratings from RAWG (key via env var).")
    parser.add_argument("--db", default="data/library.db")
    parser.add_argument("--limit", type=int, default=None, help="max new games to fetch this run")
    parser.add_argument("--dry-run", action="store_true", help="match and report only; write nothing")
    parser.add_argument("--threshold", type=float, default=0.85, help="title similarity threshold 0-1 (default 0.85)")
    parser.add_argument("--delay", type=float, default=0.1, help="seconds between API calls (default 0.1)")
    parser.add_argument("--api-key-env", default="RAWG_API_KEY", help="env var holding the RAWG key")
    args = parser.parse_args(argv)
    try:
        report = enrich_ratings(
            Path(args.db),
            limit=args.limit,
            dry_run=args.dry_run,
            threshold=args.threshold,
            delay=args.delay,
            api_key_env=args.api_key_env,
        )
    except RuntimeError as e:
        print(f"error: {e}")
        return 2
    for key in ("total_games", "already_cached", "considered", "enriched"):
        print(f"{key}: {report[key]}")
    if report["dry_run"]:
        print("dry_run: true (nothing written)")
    for label in ("unmatched", "no_score"):
        if report[label]:
            print(f"{label} ({len(report[label])}):")
            for title in report[label]:
                print(f"  - {title}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
