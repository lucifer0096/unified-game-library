"""Backlog picker: rank owned-but-unplayed games for a time budget and mood.

Score combines composite rating, length fit, genre preference from playtime
history, and recency added. Every pick shows score breakdown.
Missing length lowers confidence (does not silently count as short).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .dates import normalize_acquired_date
from .ratings import ranked_library


def _parse_date(d):
    if not d:
        return None
    # Imports normalise to ISO, but DBs imported before that hold raw store
    # formats ("17 May, 2024" / "Dec 20, 2026"); accept those too so recency
    # scoring works on already-imported libraries. Unknown -> None (never guessed).
    iso = normalize_acquired_date(d)
    if iso is None:
        return None
    try:
        return datetime.strptime(iso, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except Exception:
        return None


def _recency_score(date_str):
    dt = _parse_date(date_str)
    if not dt:
        return 0.0
    days = max(0, (datetime.now(timezone.utc) - dt).days)
    # newer = higher (cap at 2 years)
    return max(0.0, 1.0 - min(days, 730) / 730)


def _genre_preference(playtime_history: dict[str, float], genre: str | None) -> float:
    if not genre:
        return 0.5
    total = sum(playtime_history.values()) or 0.0
    if total <= 0:
        return 0.5
    return min(1.0, float(playtime_history.get(genre.lower(), 0.0)) / total + 0.2)


def pick_backlog(db_path, *, time_available_hours: float, genre: str | None = None,
                 platform: str | None = None, min_rating: float = 0,
                 genre_map: dict[str, list[str]] | None = None,
                 length_map: dict[str, float] | None = None,
                 playtime_history: dict[str, float] | None = None,
                 limit: int = 10) -> list[dict]:
    """Return ranked picks. length_map gives estimated hours to beat (optional)."""
    genre_map = genre_map or {}
    length_map = length_map or {}
    playtime_history = playtime_history or {}
    rows = ranked_library(db_path)
    picks = []
    for r in rows:
        # exclude already played and subscription-expired (subscription_access is not owned backlog)
        if r["status"] != "owned":
            continue
        if (r["playtime_hours"] or 0) > 0:
            continue
        if platform and platform not in r["platforms"]:
            continue
        rating = r["rating"] if r["rating"] is not None else 0.0
        if rating < float(min_rating):
            continue
        title_genres = [g for g, titles in genre_map.items() if r["title"] in titles]
        if genre and genre.lower() not in [g.lower() for g in title_genres]:
            # allow if no genre map info? keep strict when genre specified and mapped
            if any(genre_map.values()):
                continue
        # length fit
        est = length_map.get(r["title"])
        if est is None:
            length_fit = 0.3  # missing length lowers confidence/fit
            length_note = "unknown length (low confidence)"
        else:
            # best when fits within budget; penalize if much longer
            if est <= time_available_hours:
                length_fit = 1.0 - (abs(time_available_hours - est) / max(time_available_hours, 1)) * 0.3
            else:
                length_fit = max(0.0, 1.0 - (est - time_available_hours) / max(est, 1))
            length_note = f"~{est}h"
        rating_s = (rating / 100.0)
        genre_pref = _genre_preference(playtime_history, genre)
        recency = _recency_score(r["date_added"])
        # weights: rating 45, length 25, genre 20, recency 10
        total = (rating_s * 45) + (length_fit * 25) + (genre_pref * 20) + (recency * 10)
        picks.append({
            "title": r["title"],
            "platforms": r["platforms"],
            "date_added": r["date_added"],
            "rating": r["rating"],
            "rating_sources": r["rating_sources"],
            "source_count": r["source_count"],
            "estimated_hours": est,
            "score": round(total, 2),
            "breakdown": {
                "rating": round(rating_s * 45, 2),
                "length_fit": round(length_fit * 25, 2),
                "genre_preference": round(genre_pref * 20, 2),
                "recency_added": round(recency * 10, 2),
            },
            "length_note": length_note,
        })
    picks.sort(key=lambda x: (-x["score"], x["title"].lower()))
    return picks[:limit]
