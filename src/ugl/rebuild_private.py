"""Rebuild the private library DB from extracted store CSVs (issue #12).

Rahul's real store exports (extracted by Muse, held outside git) are dropped
into ``data/private/`` as:

    steam_licenses.csv, epic_purchases.csv, gog_library.csv

This CLI imports every CSV in that folder into ``data/private/library.db``
from scratch and prints a counts summary (per-store rows, unique games,
copies, cross-store duplicates). Cross-store duplicates are kept as separate
copies (owner decision) and only flagged in the summary.

Real CSVs, the DB, store usernames/SteamIDs and API keys must never be
committed -- ``data/private/`` and ``*.db`` are gitignored, and a test guards
that no private path is ever git-tracked.

Run with:
    ugl-rebuild-private [--dir data/private] [--db data/private/library.db]
    python -m ugl.rebuild_private --help
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

from .db import init_db
from .import_csv import import_csv
from .importers import (
    import_ea_library,
    import_epic_transactions,
    import_gog_library,
    import_legacy_games,
    import_luna_library,
    import_prime_gaming_claims,
    import_steam_licenses,
)
from .matching import duplicate_report

# Filename fragments -> importer. First match wins, in this order.
_IMPORTERS = (
    ("steam", import_steam_licenses),
    ("epic", import_epic_transactions),
    ("gog", import_gog_library),
    ("prime", import_prime_gaming_claims),
    ("legacy", import_legacy_games),
    ("luna", import_luna_library),
    ("ea", import_ea_library),
)


def _importer_for(filename: str):
    name = filename.lower()
    for fragment, fn in _IMPORTERS:
        if fragment in name:
            return fn
    return import_csv


def rebuild_private(private_dir="data/private", db_path="data/private/library.db") -> dict:
    """Import every CSV in ``private_dir`` into a fresh DB at ``db_path``."""
    private_dir = Path(private_dir)
    db_path = Path(db_path)
    if not private_dir.is_dir():
        raise RuntimeError(f"private dir not found: {private_dir} (drop the extracted store CSVs there first)")
    csv_files = sorted(p for p in private_dir.glob("*.csv"))
    if not csv_files:
        raise RuntimeError(f"no CSVs found in {private_dir} (expected e.g. steam_licenses.csv, epic_purchases.csv, gog_library.csv)")

    # From scratch: remove any existing DB (and sqlite sidecars), then recreate.
    db_path.parent.mkdir(parents=True, exist_ok=True)
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(str(db_path) + suffix)
        if candidate.exists():
            candidate.unlink()
    init_db(db_path).close()

    per_file = []
    for csv_path in csv_files:
        result = _importer_for(csv_path.name)(csv_path, db_path)
        per_file.append({"file": csv_path.name, **{k: result.get(k) for k in ("rows", "platform", "unparseable_dates") if k in result}})

    conn = sqlite3.connect(str(db_path))
    unique_games = conn.execute("SELECT COUNT(*) FROM canonical_games").fetchone()[0]
    total_copies = conn.execute("SELECT COUNT(*) FROM copies").fetchone()[0]
    owned_copies = conn.execute("SELECT COUNT(*) FROM copies WHERE status='owned'").fetchone()[0]
    conn.close()

    duplicates = duplicate_report(db_path)
    return {
        "files": per_file,
        "unique_games": int(unique_games),
        "copies": int(total_copies),
        "owned_copies": int(owned_copies),
        "cross_store_duplicates": [
            {"game": d["canonical_game"], "platforms": sorted({c["platform"] for c in d["copies"]})} for d in duplicates
        ],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Rebuild data/private/library.db from extracted store CSVs.")
    parser.add_argument("--dir", default="data/private", help="folder holding the extracted store CSVs")
    parser.add_argument("--db", default="data/private/library.db", help="library DB to (re)build")
    args = parser.parse_args(argv)
    try:
        summary = rebuild_private(args.dir, args.db)
    except RuntimeError as e:
        print(f"error: {e}")
        return 2
    print("per-store imports:")
    for entry in summary["files"]:
        bits = [f"  {entry['file']}: rows={entry.get('rows')}"]
        if entry.get("platform"):
            bits.append(f"platform={entry['platform']}")
        if entry.get("unparseable_dates"):
            bits.append(f"unparseable_dates={entry['unparseable_dates']}")
        print(" ".join(bits))
    print(f"unique_games: {summary['unique_games']}")
    print(f"copies: {summary['copies']} (owned: {summary['owned_copies']})")
    dups = summary["cross_store_duplicates"]
    print(f"cross_store_duplicates: {len(dups)} (kept as separate copies, flagged only)")
    for d in dups:
        print(f"  - {d['game']}: {', '.join(d['platforms'])}")
    print(f"wrote {args.db}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
