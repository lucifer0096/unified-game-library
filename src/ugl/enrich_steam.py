"""Ratings enrichment from the Steam public store endpoints (issue #10 update).

RAWG login is not working for the owner, so the keyless fallback is the
Steam public store API -- no API key required:

- Title search:   ``/api/storesearch/?term=...`` -> candidate appids
- App details:    ``/api/appdetails?appids=...`` -> Metacritic score when present
- App reviews:    ``/appreviews/<id>?json=1``    -> positive-review percentage

Scores are cached via ``ratings.cache_rating`` (source + fetched_at), keeping
the cache source-agnostic so RAWG (``ugl-enrich-rawg``) can be added later if
its login is fixed. Metacritic is cached as ``steam_metacritic``; otherwise
the positive-review percentage (minimum ``--min-reviews`` total reviews) is
cached as ``steam_review_pct``. Both are already on a 0-100 scale.

Matching is fuzzy (``matching.similarity``, ``--threshold`` default 0.85);
unmatched titles are reported, never guessed. Resumable (already-cached
games skipped); ``--limit`` caps new fetches per run; ``--dry-run`` writes
nothing; ``--delay`` spaces requests for rate limits.

Run with:
    ugl-enrich-steam [--db PATH] [--limit N] [--dry-run]
    python -m ugl.enrich_steam --help
"""

from __future__ import annotations

import argparse
import re
import json
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from .matching import similarity
from .ratings import cache_rating, ensure_ratings_table

STORE_URL = "https://store.steampowered.com"
SOURCE_METACRITIC = "steam_metacritic"
SOURCE_REVIEW_PCT = "steam_review_pct"


class SteamStoreClient:
    """Thin Steam public-store client (stdlib only, no API key)."""

    def __init__(self, *, timeout: float = 30.0):
        self._timeout = timeout

    def _get_json(self, url: str):
        req = urllib.request.Request(url, headers={"User-Agent": "unified-game-library/0.1"})
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:  # noqa: S310 (fixed https host)
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            raise RuntimeError(
                f"Steam store request failed: HTTP {e.code} for {url}. "
                "Possibly rate-limited -- wait and re-run (already-cached games are skipped)."
            ) from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"Steam store request failed: {e.reason}") from e
        except json.JSONDecodeError as e:
            raise RuntimeError(
                f"Steam store returned non-JSON for {url} (possible redirect/bot wall); "
                "re-run later -- already-cached games are skipped."
            ) from e

    def search(self, title: str) -> list[dict]:
        params = urllib.parse.urlencode({"term": title, "l": "en", "cc": "US"})
        payload = self._get_json(f"{STORE_URL}/api/storesearch/?{params}")
        return [
            {"id": item.get("id"), "name": item.get("name") or "", "metascore": item.get("metascore")}
            for item in (payload.get("items") or [])
            if item.get("id") is not None
        ]

    def appdetails(self, appid: int) -> dict | None:
        payload = self._get_json(f"{STORE_URL}/api/appdetails?appids={int(appid)}")
        entry = (payload or {}).get(str(appid)) or {}
        return entry.get("data") if entry.get("success") else None

    def appreviews_summary(self, appid: int) -> dict | None:
        # Best-effort: this endpoint currently 302-redirects to the store
        # homepage for many clients (bot wall). Failure here must never sink
        # the run -- Metacritic (search/appdetails) still scores the game,
        # and review_pct is used whenever the endpoint does respond.
        params = urllib.parse.urlencode({"json": 1, "language": "en", "purchase_type": "all", "num_per_page": 0})
        try:
            payload = self._get_json(f"{STORE_URL}/appreviews/{int(appid)}?{params}")
        except RuntimeError:
            return None
        if not payload or payload.get("success") != 1:
            return None
        return payload.get("query_summary") or {}

    def app_page_review_summary(self, appid: int) -> dict | None:
        """Fallback when /appreviews is walled: parse the store page's own
        overall review summary ("98% of the 86,069 user reviews for this
        game are positive"). Best-effort; None on any failure."""
        req = urllib.request.Request(
            f"{STORE_URL}/app/{int(appid)}/",
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120 Safari/537.36"},
        )
        try:
            with urllib.request.urlopen(req, timeout=self._timeout) as resp:  # noqa: S310 (fixed https host)
                html = resp.read().decode("utf-8", errors="ignore")
        except Exception:
            return None
        return parse_page_review_summary(html)


_PAGE_REVIEW_PATTERNS = (
    r"(\d{1,3})%\s*of the\s*([\d,]+)\s*user reviews for this game are positive",
    r"(\d{1,3})%\s*of the\s*([\d,]+)\s*user reviews in your language are positive",
)


def parse_page_review_summary(html: str) -> dict | None:
    """Overall positive-review % + count from a Steam store page's text, or None."""
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html or ""))
    for pattern in _PAGE_REVIEW_PATTERNS:
        m = re.search(pattern, text, re.I)
        if m:
            return {"review_score_pct": int(m.group(1)), "total_reviews": int(m.group(2).replace(",", ""))}
    return None


def score_from_steam(details: dict | None, summary: dict | None, *, min_reviews: int = 10,
                     search_result: dict | None = None) -> tuple[str, float] | None:
    """(source, score_0_100): appdetails Metacritic, else search metascore, else review %."""
    metacritic = (details or {}).get("metacritic") or {}
    if metacritic.get("score") is not None:
        return SOURCE_METACRITIC, float(metacritic["score"])
    search_meta = (search_result or {}).get("metascore")
    if search_meta not in (None, "", 0, "0"):
        try:
            return SOURCE_METACRITIC, float(search_meta)
        except (TypeError, ValueError):
            pass
    if summary:
        pct = summary.get("review_score_pct")
        total = summary.get("total_reviews", summary.get("num_reviews"))
        if pct is not None and total is not None and int(total) >= min_reviews:
            return SOURCE_REVIEW_PCT, float(pct)
    return None


def best_match(title: str, results: list[dict], threshold: float = 0.85) -> tuple[dict, float] | None:
    """Highest-similarity search result at/above threshold, else None (never guess)."""
    best = None
    best_score = -1.0
    for result in results:
        score = similarity(title, result.get("name") or "")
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


def ensure_attempts_table(db_path) -> None:
    """Negative cache: games already attempted with outcome unmatched/no_score.

    Without this, resumable batches re-search the same first --limit
    uncached games forever (unmatched games never enter ratings_cache, so
    the window never advances). Attempts are recorded per outcome; use
    --retry-failed to re-attempt them.
    """
    conn = sqlite3.connect(str(db_path))
    conn.execute("""CREATE TABLE IF NOT EXISTS enrichment_attempts (
        canonical_game_id INTEGER PRIMARY KEY,
        outcome TEXT NOT NULL,
        attempted_at TEXT NOT NULL
    )""")
    conn.commit(); conn.close()


def _attempted_ids(db_path) -> set[int]:
    ensure_attempts_table(db_path)
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute("SELECT canonical_game_id FROM enrichment_attempts").fetchall()
    finally:
        conn.close()
    return {int(r[0]) for r in rows}


def _record_attempt(db_path, game_id: int, outcome: str) -> None:
    from datetime import datetime, timezone
    ensure_attempts_table(db_path)
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "INSERT OR REPLACE INTO enrichment_attempts (canonical_game_id, outcome, attempted_at) VALUES (?,?,?)",
        (game_id, outcome, datetime.now(timezone.utc).replace(microsecond=0).isoformat()),
    )
    conn.commit(); conn.close()


def _already_cached_ids(db_path) -> set[int]:
    ensure_ratings_table(db_path)
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute("SELECT DISTINCT canonical_game_id FROM ratings_cache").fetchall()
    finally:
        conn.close()
    return {int(r[0]) for r in rows}


def enrich_ratings_steam(
    db_path,
    *,
    client=None,
    limit: int | None = None,
    dry_run: bool = False,
    threshold: float = 0.85,
    delay: float = 0.3,
    min_reviews: int = 10,
    retry_failed: bool = False,
) -> dict:
    """Fetch + cache Steam scores for canonical games missing one. No API key needed."""
    client = client or SteamStoreClient()
    games = _canonical_games(db_path)
    cached = _already_cached_ids(db_path)
    attempted = set() if retry_failed else _attempted_ids(db_path)
    report = {
        "total_games": len(games),
        "already_cached": 0,
        "considered": 0,
        "enriched": 0,
        "already_failed": 0,
        "dry_run": bool(dry_run),
        "unmatched": [],
        "no_score": [],
    }
    for game_id, title in games:
        if game_id in cached:
            report["already_cached"] += 1
            continue
        if game_id in attempted:
            report["already_failed"] = report.get("already_failed", 0) + 1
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
            if not dry_run:
                _record_attempt(db_path, game_id, "unmatched")
            continue
        result, confidence = match
        appid = int(result["id"])
        details = client.appdetails(appid)
        if delay:
            time.sleep(delay)
        # Metacritic (appdetails/search) wins outright -- only spend the
        # extra review-endpoint calls when there is no Metacritic score.
        scored = score_from_steam(details, None, min_reviews=min_reviews, search_result=result)
        summary = None
        if scored is None:
            summary = client.appreviews_summary(appid)
            if delay:
                time.sleep(delay)
            if summary is None:
                page_summary_fn = getattr(client, "app_page_review_summary", None)
                if page_summary_fn is not None:
                    summary = page_summary_fn(appid)
                    if delay:
                        time.sleep(delay)
            scored = score_from_steam(details, summary, min_reviews=min_reviews, search_result=result)
        if scored is None:
            report["no_score"].append(title)
            if not dry_run:
                _record_attempt(db_path, game_id, "no_score")
            continue
        source, score = scored
        if not dry_run:
            cache_rating(
                db_path,
                game_id,
                source,
                score,
                meta={
                    "steam_appid": appid,
                    "steam_name": result.get("name"),
                    "match_confidence": round(confidence, 3),
                    "review_count": (summary or {}).get("total_reviews", (summary or {}).get("num_reviews")),
                },
            )
        report["enriched"] += 1
    return report


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Enrich cached game ratings from the Steam public store (no API key).")
    parser.add_argument("--db", default="data/library.db")
    parser.add_argument("--limit", type=int, default=None, help="max new games to fetch this run")
    parser.add_argument("--dry-run", action="store_true", help="match and report only; write nothing")
    parser.add_argument("--threshold", type=float, default=0.85, help="title similarity threshold 0-1 (default 0.85)")
    parser.add_argument("--delay", type=float, default=0.3, help="seconds between API calls (default 0.3)")
    parser.add_argument("--min-reviews", type=int, default=10, help="minimum total reviews for review_pct scores (default 10)")
    parser.add_argument("--retry-failed", action="store_true", help="re-attempt games previously recorded unmatched/no_score")
    args = parser.parse_args(argv)
    try:
        report = enrich_ratings_steam(
            Path(args.db),
            limit=args.limit,
            dry_run=args.dry_run,
            threshold=args.threshold,
            delay=args.delay,
            min_reviews=args.min_reviews,
            retry_failed=args.retry_failed,
        )
    except RuntimeError as e:
        print(f"error: {e}")
        return 2
    for key in ("total_games", "already_cached", "already_failed", "considered", "enriched"):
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
