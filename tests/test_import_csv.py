from pathlib import Path
import sqlite3

from ugl.import_csv import import_csv, normalize_title
from ugl.db import init_db


def test_normalize_title():
    assert normalize_title("  Demo: Quest!!  ") == "demo quest"


def test_demo_import(tmp_path: Path):
    repo = Path(__file__).resolve().parents[1]
    db = tmp_path / "library.db"
    counts = import_csv(repo / "data" / "demo_library.csv", db)

    assert counts["rows"] == 8
    assert counts["canonical_games"] == 7  # Demo Quest deduped
    assert counts["copies"] == 7  # wishlist row not a copy
    assert counts["wishlist"] == 1

    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row

    # Demo Quest is one canonical game with two copies
    dq = conn.execute("SELECT id FROM canonical_games WHERE normalized_title='demo quest'").fetchone()
    assert dq is not None
    copies = conn.execute(
        "SELECT platform, status FROM copies WHERE canonical_game_id=? ORDER BY platform",
        (dq["id"],),
    ).fetchall()
    assert [(r["platform"], r["status"]) for r in copies] == [
        ("Epic Games Store", "owned"),
        ("Steam", "owned"),
    ]

    # Prime Gaming redeemed on Epic and GOG are copies on those platforms (source prime_gaming)
    prime = conn.execute(
        """SELECT c.platform, c.status, a.acquisition_source
           FROM copies c JOIN acquisitions a ON a.copy_id=c.id
           WHERE a.acquisition_source='prime_gaming'
           ORDER BY c.platform"""
    ).fetchall()
    assert [(r["platform"], r["status"], r["acquisition_source"]) for r in prime] == [
        ("Epic Games Store", "owned", "prime_gaming"),
        ("GOG", "owned", "prime_gaming"),
        ("Legacy Games", "owned", "prime_gaming"),
    ]

    # Luna subscription_access title exists and is not counted as owned
    luna = conn.execute(
        "SELECT platform, status FROM copies WHERE platform='Amazon Luna'"
    ).fetchone()
    assert (luna["platform"], luna["status"]) == ("Amazon Luna", "subscription_access")
    owned = conn.execute("SELECT COUNT(*) FROM copies WHERE status='owned'").fetchone()[0]
    sub = conn.execute("SELECT COUNT(*) FROM copies WHERE status='subscription_access'").fetchone()[0]
    assert owned == 6
    assert sub == 1

    # wishlist stored in wishlist table
    wl = conn.execute("SELECT platform FROM wishlist").fetchall()
    assert [r["platform"] for r in wl] == ["Steam"]

    conn.close()
