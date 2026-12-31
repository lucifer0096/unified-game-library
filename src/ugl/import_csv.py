"""CSV importer for the unified game library demo/exports.

Maps a row into canonical_games/copies/acquisitions/wishlist.
- platform = where the copy lives
- acquisition_source = how it was obtained (e.g. prime_gaming)
- status = owned / subscription_access / unredeemed_code / wishlist

Prime Gaming redeemed on Epic/GOG is stored as an Epic/GOG copy with
acquisition_source=prime_gaming (not an extra Amazon copy).
"""

from __future__ import annotations

import csv
import re
from pathlib import Path

from .dates import is_unparseable_date, normalize_acquired_date
from .db import init_db


def normalize_title(title: str) -> str:
    t = (title or "").strip().lower()
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _f(val):
    try:
        if val is None or str(val).strip() == "":
            return None
        return float(val)
    except (TypeError, ValueError):
        return None


def _s(val):
    if val is None:
        return None
    v = str(val).strip()
    return v or None


def import_csv(csv_path: str | Path, db_path: str | Path) -> dict:
    csv_path = Path(csv_path)
    conn = init_db(db_path)
    counts = {"rows": 0, "canonical_games": 0, "copies": 0, "acquisitions": 0, "wishlist": 0, "unparseable_dates": 0}
    with csv_path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            counts["rows"] += 1
            title = _s(row.get("title")) or _s(row.get("game")) or _s(row.get("name"))
            if not title:
                continue
            norm = normalize_title(title)
            platform = _s(row.get("platform")) or "Unknown"
            status = (_s(row.get("status")) or "owned").lower()
            source = (_s(row.get("acquisition_source")) or "unknown").lower()
            raw_date = _s(row.get("acquired_date"))
            acquired_date = normalize_acquired_date(raw_date)
            if is_unparseable_date(raw_date):
                counts["unparseable_dates"] += 1
            price_paid = _f(row.get("price_paid"))
            currency = _s(row.get("currency"))
            playtime_hours = _f(row.get("playtime_hours")) or 0.0

            # canonical game (dedupe by normalized title)
            cur = conn.execute("SELECT id FROM canonical_games WHERE normalized_title = ?", (norm,))
            found = cur.fetchone()
            if found:
                game_id = int(found["id"])
            else:
                cur = conn.execute(
                    "INSERT INTO canonical_games (title, normalized_title) VALUES (?, ?)",
                    (title, norm),
                )
                game_id = int(cur.lastrowid)
                counts["canonical_games"] += 1

            date_source = "csv" if acquired_date else None
            date_confidence = "exact" if acquired_date else None

            if status == "wishlist":
                conn.execute(
                    """INSERT INTO wishlist (canonical_game_id, platform, added_date, date_source, date_confidence, notes)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (game_id, platform, acquired_date, date_source, date_confidence, None),
                )
                counts["wishlist"] += 1
                continue

            # copy (one per game+platform+status)
            cur = conn.execute(
                "SELECT id FROM copies WHERE canonical_game_id=? AND platform=? AND status=?",
                (game_id, platform, status),
            )
            found_copy = cur.fetchone()
            if found_copy:
                copy_id = int(found_copy["id"])
                conn.execute(
                    "UPDATE copies SET playtime_hours = MAX(playtime_hours, ?) WHERE id=?",
                    (playtime_hours, copy_id),
                )
            else:
                cur = conn.execute(
                    """INSERT INTO copies (canonical_game_id, platform, status, playtime_hours)
                       VALUES (?, ?, ?, ?)""",
                    (game_id, platform, status, playtime_hours),
                )
                copy_id = int(cur.lastrowid)
                counts["copies"] += 1

            conn.execute(
                """INSERT INTO acquisitions (copy_id, acquisition_source, acquired_date, date_source, date_confidence, price_paid, currency)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (copy_id, source, acquired_date, date_source, date_confidence, price_paid, currency),
            )
            counts["acquisitions"] += 1

    conn.commit()
    # summary
    counts["owned_copies"] = conn.execute("SELECT COUNT(*) FROM copies WHERE status='owned'").fetchone()[0]
    counts["subscription_access_copies"] = conn.execute(
        "SELECT COUNT(*) FROM copies WHERE status='subscription_access'"
    ).fetchone()[0]
    conn.close()
    return counts


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description="Import a game library CSV into SQLite.")
    parser.add_argument("--csv", default="data/demo_library.csv")
    parser.add_argument("--db", default="data/library.db")
    args = parser.parse_args(argv)
    counts = import_csv(args.csv, args.db)
    for k, v in counts.items():
        print(f"{k}: {v}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
