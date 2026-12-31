"""Private rebuild + gitignore guard tests (issue #12). Fixtures only -- no real data."""

import sqlite3
import subprocess
from pathlib import Path

from ugl.rebuild_private import rebuild_private

REPO = Path(__file__).resolve().parents[1]


def _write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _fixture_private_dir(tmp_path):
    private = tmp_path / "private"
    _write(private / "steam_licenses.csv",
           "title,acquired_date,price_paid,currency\n"
           '"Shared Game","17 May, 2024",9.99,USD\n'
           '"Steam Only Game","1 Jan, 2023",4.99,USD\n')
    _write(private / "epic_purchases.csv",
           "title,acquired_date,price_paid,currency\n"
           '"Shared Game","Dec 20, 2026",0.00,USD\n'
           '"Epic Only Game","Nov 2, 2025",19.99,USD\n')
    _write(private / "gog_library.csv",
           "title,order_date,acquisition_source,price_paid,currency\n"
           'GOG Game,2025-03-29,prime_gaming,0.00,USD\n'
           '"Quoted, Comma Game",2025-06-15,free,0.00,USD\n')
    return private


def _query(db, sql):
    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(sql).fetchall()
    conn.close()
    return rows


def test_rebuild_from_store_csvs(tmp_path):
    private = _fixture_private_dir(tmp_path)
    db = private / "library.db"
    summary = rebuild_private(private, db)

    assert summary["unique_games"] == 5
    assert summary["copies"] == 6
    assert summary["owned_copies"] == 6
    # cross-store duplicate kept as separate copies, only flagged
    assert summary["cross_store_duplicates"] == [
        {"game": "Shared Game", "platforms": ["Epic Games Store", "Steam"]}
    ]
    assert {f["file"] for f in summary["files"]} == {
        "steam_licenses.csv", "epic_purchases.csv", "gog_library.csv"
    }

    # real-format dates normalised to ISO at import (Steam/Epic/GOG)
    rows = _query(db, "SELECT g.title, c.platform, a.acquired_date, a.acquisition_source "
                      "FROM canonical_games g JOIN copies c ON c.canonical_game_id=g.id "
                      "JOIN acquisitions a ON a.copy_id=c.id ORDER BY g.title, c.platform")
    by_key = {(r["title"], r["platform"]): (r["acquired_date"], r["acquisition_source"]) for r in rows}
    assert by_key[("Shared Game", "Steam")] == ("2024-05-17", "purchase")
    assert by_key[("Shared Game", "Epic Games Store")] == ("2026-12-20", "purchase")
    assert by_key[("GOG Game", "GOG")] == ("2025-03-29", "prime_gaming")   # GOG acquisition_source honoured
    assert by_key[("Quoted, Comma Game", "GOG")] == ("2025-06-15", "free")  # quoted title with comma


def test_rebuild_is_from_scratch(tmp_path):
    private = _fixture_private_dir(tmp_path)
    db = private / "library.db"
    first = rebuild_private(private, db)
    second = rebuild_private(private, db)
    assert second["unique_games"] == first["unique_games"] == 5
    assert second["copies"] == first["copies"] == 6  # not doubled on re-run


def test_rebuild_missing_dir_errors(tmp_path):
    import pytest
    with pytest.raises(RuntimeError, match="private dir not found"):
        rebuild_private(tmp_path / "nope", tmp_path / "library.db")


def test_private_paths_are_gitignored_and_untracked():
    gitignore = (REPO / ".gitignore").read_text(encoding="utf-8")
    assert "data/private/" in gitignore
    assert "*.db" in gitignore

    private_paths = [
        "data/private/steam_licenses.csv",
        "data/private/epic_purchases.csv",
        "data/private/gog_library.csv",
        "data/private/library.db",
        "data/private/rawg.env",
    ]
    for path in private_paths:
        checked = subprocess.run(
            ["git", "check-ignore", "-q", path], cwd=REPO, capture_output=True, text=True
        )
        assert checked.returncode == 0, f"{path} is not gitignored"
        tracked = subprocess.run(
            ["git", "ls-files", "--", path], cwd=REPO, capture_output=True, text=True
        )
        assert tracked.stdout.strip() == "", f"{path} is git-tracked!"
