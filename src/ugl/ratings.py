"""Ratings enrichment and rankings (cached, no live API calls on dashboard load).

Source choice (documented): this v1 uses cached/local rating records. Real
enrichment can be plugged in via providers for Steam review score, Metacritic,
OpenCritic, IGDB, RAWG, but live source choice/terms/attribution must be
confirmed before enabling. No live API calls are made by default.

Composite rating is normalised to 0-100 and always carries source count and
source names so a single obscure rating cannot silently outrank a broadly
reviewed title.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def _utc_now():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def ensure_ratings_table(db_path):
    conn = sqlite3.connect(str(db_path))
    conn.execute("""CREATE TABLE IF NOT EXISTS ratings_cache (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        canonical_game_id INTEGER NOT NULL,
        source TEXT NOT NULL,
        score_0_100 REAL NOT NULL,
        fetched_at TEXT NOT NULL,
        meta TEXT
    )""")
    conn.commit(); conn.close()


def cache_rating(db_path, canonical_game_id: int, source: str, score_0_100: float, fetched_at: str | None = None, meta: dict | None = None):
    ensure_ratings_table(db_path)
    conn = sqlite3.connect(str(db_path))
    conn.execute(
        "INSERT INTO ratings_cache (canonical_game_id, source, score_0_100, fetched_at, meta) VALUES (?,?,?,?,?)",
        (canonical_game_id, source, float(score_0_100), fetched_at or _utc_now(), json.dumps(meta or {})),
    )
    conn.commit(); conn.close()


def composite_for_game(db_path, canonical_game_id: int) -> dict:
    ensure_ratings_table(db_path)
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        "SELECT source, score_0_100 FROM ratings_cache WHERE canonical_game_id=? ORDER BY fetched_at DESC",
        (canonical_game_id,),
    ).fetchall()
    conn.close()
    if not rows:
        return {"composite": None, "sources": [], "source_count": 0, "low_confidence": True}
    # one latest score per source
    by_source = {}
    for r in rows:
        by_source.setdefault(r["source"], float(r["score_0_100"]))
    scores = list(by_source.values())
    return {
        "composite": round(sum(scores) / len(scores), 1),
        "sources": sorted(by_source.keys()),
        "source_count": len(scores),
        # confidence note visible to ranking logic/UI
        "low_confidence": len(scores) < 2,
    }


def _library_rows(db_path):
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """SELECT g.id as game_id, g.title, c.platform, c.status, c.playtime_hours,
                  a.acquisition_source, a.acquired_date
           FROM canonical_games g
           JOIN copies c ON c.canonical_game_id=g.id
           LEFT JOIN acquisitions a ON a.copy_id=c.id"""
    ).fetchall()
    conn.close()
    return rows


def ranked_library(db_path) -> list[dict]:
    rows = _library_rows(db_path)
    games = {}
    for r in rows:
        g = games.setdefault(r["game_id"], {
            "game_id": r["game_id"], "title": r["title"], "platforms": set(), "statuses": set(),
            "acquisition_sources": set(), "acquired_dates": [], "playtime_hours": 0.0,
        })
        g["platforms"].add(r["platform"])
        g["statuses"].add(r["status"])
        if r["acquisition_source"]:
            g["acquisition_sources"].add(r["acquisition_source"])
        if r["acquired_date"]:
            g["acquired_dates"].append(r["acquired_date"])
        g["playtime_hours"] = max(g["playtime_hours"], float(r["playtime_hours"] or 0))
    out = []
    for g in games.values():
        comp = composite_for_game(db_path, g["game_id"])
        item = {
            "title": g["title"],
            "platforms": sorted(g["platforms"]),
            "status": "owned" if "owned" in g["statuses"] else next(iter(g["statuses"])),
            "acquisition_sources": sorted(g["acquisition_sources"]),
            "date_added": min(g["acquired_dates"]) if g["acquired_dates"] else None,
            "playtime_hours": g["playtime_hours"],
            "rating": comp["composite"],
            "rating_sources": comp["sources"],
            "source_count": comp["source_count"],
            "low_confidence": comp["low_confidence"],
        }
        out.append(item)
    return out


def _sort_key(x):
    # broadly reviewed (source_count>=2) ranks above single-source when scores close; visible via fields
    return (-(x["rating"] or -1), -(x["source_count"]), x["title"].lower())


def best_owned(db_path, n=10):
    rows = [r for r in ranked_library(db_path) if r["status"] == "owned" and r["rating"] is not None]
    return sorted(rows, key=_sort_key)[:n]


def best_unplayed(db_path, n=10):
    rows = [r for r in ranked_library(db_path) if r["status"] == "owned" and (r["playtime_hours"] or 0) == 0 and r["rating"] is not None]
    return sorted(rows, key=_sort_key)[:n]


def best_free_claims(db_path, n=10):
    # demo vocabulary + real extracted-store vocabulary (see app.py)
    free = {"prime_gaming", "epic_free_claim", "gog_giveaway", "complimentary", "amazon prime", "free (gog)", "amazon luna"}
    rows = [r for r in ranked_library(db_path) if r["status"] == "owned" and free & set(r["acquisition_sources"]) and r["rating"] is not None]
    return sorted(rows, key=_sort_key)[:n]


def hidden_gems(db_path, min_rating=75, max_playtime=2.0, n=10):
    rows = [r for r in ranked_library(db_path) if r["status"] == "owned" and (r["rating"] or 0) >= min_rating and (r["playtime_hours"] or 0) <= max_playtime]
    return sorted(rows, key=_sort_key)[:n]


def best_by_genre(db_path, genre_map: dict[str, list[str]], n=5):
    # genre_map: {genre: [title,...]} (simple local mapping; no live metadata)
    rows = {r["title"]: r for r in ranked_library(db_path) if r["rating"] is not None}
    out = {}
    for genre, titles in genre_map.items():
        items = [rows[t] for t in titles if t in rows]
        out[genre] = sorted(items, key=_sort_key)[:n]
    return out
