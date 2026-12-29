import sqlite3
from pathlib import Path

from ugl.importers import (
    import_epic_transactions, import_gog_library, import_ea_library,
    import_legacy_games, import_luna_library, import_prime_gaming_claims,
)

FX = Path(__file__).parent / "fixtures"


def _q(db, sql, args=()):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(sql, args).fetchall()
    conn.close()
    return rows


def test_epic_receipt_date(tmp_path):
    db = tmp_path / "l.db"
    import_epic_transactions(FX / "epic_transactions.csv", db)
    rows = _q(db, "SELECT a.acquired_date,a.date_source,a.date_confidence,c.platform,a.acquisition_source FROM acquisitions a JOIN copies c ON c.id=a.copy_id")
    assert len(rows) == 1
    r = rows[0]
    assert (r["platform"], r["acquired_date"], r["date_source"], r["date_confidence"], r["acquisition_source"]) == (
        "Epic Games Store", "2024-05-01", "receipt", "exact", "purchase"
    )


def test_gog_receipt_date(tmp_path):
    db = tmp_path / "l.db"
    import_gog_library(FX / "gog_library.csv", db)
    r = _q(db, "SELECT acquired_date,date_source FROM acquisitions")[0]
    assert (r["acquired_date"], r["date_source"]) == ("2024-06-01", "receipt")


def test_ea_import(tmp_path):
    db = tmp_path / "l.db"
    import_ea_library(FX / "ea_library.csv", db)
    r = _q(db, "SELECT platform FROM copies")[0]
    assert r["platform"] == "EA"


def test_legacy_unredeemed_not_owned(tmp_path):
    db = tmp_path / "l.db"
    import_legacy_games(FX / "legacy_games.csv", db)
    rows = _q(db, "SELECT c.status FROM copies c JOIN canonical_games g ON g.id=c.canonical_game_id ORDER BY g.title")
    statuses = [r["status"] for r in rows]
    assert "unredeemed_code" in statuses
    assert "owned" in statuses
    # unredeemed is not owned
    unredeemed = _q(db, "SELECT status FROM copies WHERE status='unredeemed_code'")
    assert len(unredeemed) == 1


def test_luna_entitlements(tmp_path):
    db = tmp_path / "l.db"
    import_luna_library(FX / "luna_library.csv", db)
    rows = _q(db, "SELECT status, COUNT(*) n FROM copies WHERE platform='Amazon Luna' GROUP BY status ORDER BY status")
    got = [(r["status"], r["n"]) for r in rows]
    assert ("owned", 1) in got
    assert ("subscription_access", 1) in got


def test_prime_gaming_maps_to_redeemed_platform(tmp_path):
    db = tmp_path / "l.db"
    import_prime_gaming_claims(FX / "prime_gaming_claims.csv", db)
    rows = _q(db, """SELECT g.title, c.platform, c.status, a.acquisition_source
                     FROM copies c JOIN canonical_games g ON g.id=c.canonical_game_id
                     JOIN acquisitions a ON a.copy_id=c.id
                     ORDER BY g.title""")
    got = [(r["title"], r["platform"], r["status"], r["acquisition_source"]) for r in rows]
    assert ("Prime Epic Game", "Epic Games Store", "owned", "prime_gaming") in got
    assert ("Prime GOG Game", "GOG", "owned", "prime_gaming") in got
    assert ("Prime Unredeemed", "Epic Games Store", "unredeemed_code", "prime_gaming") in got
    # no Amazon copy created
    platforms = {r["platform"] for r in rows}
    assert "Amazon" not in platforms
