"""Steam importer (official Web API).

Uses env vars STEAM_API_KEY and STEAM_ID (or explicit args). The API key is
never logged or committed. No live key is used in tests (fixture JSON only).

Notes:
- Steam has no purchase-date API. acquired_date is left unknown unless a
  receipt/export supplies it; we record a snapshot with first_seen_snapshot.
- Private profile / empty response is treated as an error with a clear message
  (not a fake zero library).
"""

from __future__ import annotations

import json
import os
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from .db import init_db
from .import_csv import normalize_title

STEAM_OWNED_URL = "https://api.steampowered.com/IPlayerService/GetOwnedGames/v0001/"


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def fetch_owned_games(steam_id: str, api_key: str, fetcher=None) -> dict:
    params = {
        "key": api_key,
        "steamid": steam_id,
        "include_appinfo": 1,
        "include_played_free_games": 1,
        "format": "json",
    }
    url = STEAM_OWNED_URL + "?" + urllib.parse.urlencode(params)
    if fetcher is None:
        with urllib.request.urlopen(url, timeout=30) as resp:  # nosec - official API URL
            return json.loads(resp.read().decode("utf-8"))
    return fetcher(url)


def _extract_games(payload: dict) -> list[dict]:
    resp = payload.get("response")
    if not isinstance(resp, dict):
        raise ValueError(
            "Steam API returned no usable response. Check STEAM_API_KEY/STEAM_ID and that the profile/game details are public."
        )
    games = resp.get("games")
    if games is None:
        # Private profile or no game details exposed.
        raise ValueError(
            "Steam profile game details are unavailable (private profile or empty response). "
            "Make game details public or provide an export; refusing to record a fake zero library."
        )
    if not isinstance(games, list):
        raise ValueError("Steam API response 'games' was not a list.")
    return games


def import_steam_payload(payload: dict, db_path: str | Path, source: str = "steam_api") -> dict:
    games = _extract_games(payload)
    conn = init_db(db_path)
    snapshot_at = _utc_now()
    conn.execute(
        "INSERT INTO snapshots (source, snapshot_at, payload_summary) VALUES (?, ?, ?)",
        (source, snapshot_at, json.dumps({"game_count": len(games)})),
    )
    counts = {"games_seen": len(games), "canonical_games": 0, "copies": 0, "acquisitions": 0}
    for g in games:
        name = str(g.get("name") or "").strip()
        if not name:
            continue
        norm = normalize_title(name)
        playtime_minutes = int(g.get("playtime_forever") or 0)
        playtime_hours = round(playtime_minutes / 60.0, 3)
        last_played = g.get("rtime_last_played")
        last_played_iso = None
        if last_played:
            try:
                last_played_iso = datetime.fromtimestamp(int(last_played), tz=timezone.utc).replace(microsecond=0).isoformat()
            except (TypeError, ValueError, OSError):
                last_played_iso = None

        row = conn.execute("SELECT id FROM canonical_games WHERE normalized_title=?", (norm,)).fetchone()
        if row:
            game_id = int(row["id"])
        else:
            cur = conn.execute(
                "INSERT INTO canonical_games (title, normalized_title) VALUES (?, ?)",
                (name, norm),
            )
            game_id = int(cur.lastrowid)
            counts["canonical_games"] += 1

        row = conn.execute(
            "SELECT id FROM copies WHERE canonical_game_id=? AND platform=? AND status=?",
            (game_id, "Steam", "owned"),
        ).fetchone()
        notes = f"last_played={last_played_iso}" if last_played_iso else None
        if row:
            copy_id = int(row["id"])
            conn.execute(
                "UPDATE copies SET playtime_hours=?, notes=COALESCE(?, notes) WHERE id=?",
                (playtime_hours, notes, copy_id),
            )
        else:
            cur = conn.execute(
                "INSERT INTO copies (canonical_game_id, platform, status, playtime_hours, notes) VALUES (?, ?, 'owned', ?, ?)",
                (game_id, "Steam", playtime_hours, notes),
            )
            copy_id = int(cur.lastrowid)
            counts["copies"] += 1

        # Steam has no purchase-date API: acquired_date unknown; record first_seen_snapshot.
        exists = conn.execute(
            "SELECT id FROM acquisitions WHERE copy_id=? AND acquisition_source='purchase' AND date_source='first_seen_snapshot'",
            (copy_id,),
        ).fetchone()
        if not exists:
            conn.execute(
                """INSERT INTO acquisitions (copy_id, acquisition_source, acquired_date, date_source, date_confidence, price_paid, currency)
                   VALUES (?, 'purchase', NULL, 'first_seen_snapshot', 'unknown', NULL, NULL)""",
                (copy_id,),
            )
            counts["acquisitions"] += 1

    conn.commit()
    conn.close()
    return counts


def import_from_env(db_path: str | Path, fetcher=None) -> dict:
    api_key = os.environ.get("STEAM_API_KEY")
    steam_id = os.environ.get("STEAM_ID")
    if not api_key or not steam_id:
        raise ValueError("STEAM_API_KEY and STEAM_ID env vars are required (key is never logged).")
    payload = fetch_owned_games(steam_id=steam_id, api_key=api_key, fetcher=fetcher)
    return import_steam_payload(payload, db_path=db_path)


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description="Import Steam owned games via official Web API.")
    parser.add_argument("--db", default="data/library.db")
    parser.add_argument("--steam-id", default=os.environ.get("STEAM_ID"))
    parser.add_argument("--api-key-env", default="STEAM_API_KEY")
    args = parser.parse_args(argv)
    api_key = os.environ.get(args.api_key_env)
    if not args.steam_id or not api_key:
        raise SystemExit("STEAM_ID and STEAM_API_KEY (or --api-key-env) are required.")
    payload = fetch_owned_games(args.steam_id, api_key)
    counts = import_steam_payload(payload, db_path=args.db)
    for k, v in counts.items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    raise SystemExit(main())
