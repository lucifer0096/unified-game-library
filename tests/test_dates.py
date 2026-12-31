"""Date normalisation tests (issue #11): Steam/Epic/GOG/demof formats -> ISO."""

import csv
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ugl.backlog import _parse_date, _recency_score, pick_backlog
from ugl.dates import is_unparseable_date, normalize_acquired_date
from ugl.import_csv import import_csv
from ugl.importers import import_epic_transactions, import_gog_library


def test_known_formats_to_iso():
    assert normalize_acquired_date("2025-03-29") == "2025-03-29"          # GOG / demo ISO
    assert normalize_acquired_date("17 May, 2024") == "2024-05-17"       # Steam licenses
    assert normalize_acquired_date("Dec 20, 2026") == "2026-12-20"       # Epic purchases
    assert normalize_acquired_date("2026-12-20T10:11:12") == "2026-12-20"
    assert normalize_acquired_date(" 2025-03-29 ") == "2025-03-29"


def test_unparseable_is_none_not_guessed():
    assert normalize_acquired_date("sometime last year") is None
    assert normalize_acquired_date("32/13/2024") is None
    assert normalize_acquired_date("") is None
    assert normalize_acquired_date(None) is None
    assert is_unparseable_date("sometime last year") is True
    assert is_unparseable_date("2025-03-29") is False
    assert is_unparseable_date("") is False
    assert is_unparseable_date(None) is False


def _write_csv(tmp_path, rows):
    path = tmp_path / "lib.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(
            f,
            fieldnames=["title", "platform", "status", "acquisition_source",
                        "acquired_date", "price_paid", "currency", "playtime_hours"],
        )
        w.writeheader()
        w.writerows(rows)
    return path


def _dates_by_title(db):
    conn = sqlite3.connect(db)
    rows = conn.execute(
        "SELECT g.title, a.acquired_date FROM canonical_games g "
        "JOIN copies c ON c.canonical_game_id=g.id "
        "JOIN acquisitions a ON a.copy_id=c.id ORDER BY g.title"
    ).fetchall()
    conn.close()
    return dict(rows)


def test_import_csv_normalises_all_formats_and_counts_bad(tmp_path):
    csv_path = _write_csv(tmp_path, [
        {"title": "Steam Game", "platform": "Steam", "status": "owned", "acquisition_source": "purchase",
         "acquired_date": "17 May, 2024", "price_paid": "10", "currency": "USD", "playtime_hours": "0"},
        {"title": "Epic Game", "platform": "Epic Games Store", "status": "owned", "acquisition_source": "purchase",
         "acquired_date": "Dec 20, 2026", "price_paid": "0", "currency": "USD", "playtime_hours": "0"},
        {"title": "GOG Game", "platform": "GOG", "status": "owned", "acquisition_source": "purchase",
         "acquired_date": "2025-03-29", "price_paid": "5", "currency": "USD", "playtime_hours": "0"},
        {"title": "Mystery Game", "platform": "Steam", "status": "owned", "acquisition_source": "purchase",
         "acquired_date": "sometime last year", "price_paid": "1", "currency": "USD", "playtime_hours": "0"},
    ])
    db = tmp_path / "l.db"
    counts = import_csv(csv_path, db)
    assert counts["unparseable_dates"] == 1
    assert _dates_by_title(db) == {
        "Steam Game": "2024-05-17",
        "Epic Game": "2026-12-20",
        "GOG Game": "2025-03-29",
        "Mystery Game": None,
    }


def test_store_importers_normalise_and_count(tmp_path):
    epic_csv = tmp_path / "epic.csv"
    epic_csv.write_text('title,acquired_date,price_paid,currency\n'
                        'Epic Receipt Game,"Dec 20, 2026",9.99,USD\n'
                        'Bad Date Game,not-a-date,1.00,USD\n', encoding="utf-8")
    db = tmp_path / "e.db"
    result = import_epic_transactions(epic_csv, db)
    assert result["unparseable_dates"] == 1
    conn = sqlite3.connect(db)
    rows = dict(conn.execute(
        "SELECT g.title, a.acquired_date FROM canonical_games g "
        "JOIN copies c ON c.canonical_game_id=g.id JOIN acquisitions a ON a.copy_id=c.id"
    ).fetchall())
    conn.close()
    assert rows == {"Epic Receipt Game": "2026-12-20", "Bad Date Game": None}

    gog_csv = tmp_path / "gog.csv"
    gog_csv.write_text("title,order_date,price_paid,currency\nGOG Order Game,2025-03-29,5.99,USD\n", encoding="utf-8")
    db2 = tmp_path / "g.db"
    assert import_gog_library(gog_csv, db2)["unparseable_dates"] == 0


def test_recency_handles_raw_store_formats():
    recent = datetime.now(timezone.utc) - timedelta(days=5)
    for raw in (recent.strftime("%Y-%m-%d"), recent.strftime("%d %B, %Y"), recent.strftime("%b %d, %Y")):
        assert _parse_date(raw) is not None, raw
        assert _recency_score(raw) > 0.9, raw
    assert _recency_score("not-a-date") == 0.0


def test_recency_nonzero_on_imported_real_format_fixture(tmp_path):
    recent = (datetime.now(timezone.utc) - timedelta(days=5)).strftime("%d %B, %Y")  # Steam format on import
    csv_path = _write_csv(tmp_path, [
        {"title": "Fresh Steam Game", "platform": "Steam", "status": "owned", "acquisition_source": "purchase",
         "acquired_date": recent, "price_paid": "10", "currency": "USD", "playtime_hours": "0"},
        {"title": "Old Steam Game", "platform": "Steam", "status": "owned", "acquisition_source": "purchase",
         "acquired_date": "1 Jan, 2020", "price_paid": "10", "currency": "USD", "playtime_hours": "0"},
    ])
    db = tmp_path / "l.db"
    import_csv(csv_path, db)
    picks = {p["title"]: p for p in pick_backlog(db, time_available_hours=10)}
    assert picks["Fresh Steam Game"]["breakdown"]["recency_added"] > 9.0
    assert picks["Old Steam Game"]["breakdown"]["recency_added"] == 0.0


def test_demo_import_unchanged(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    db = tmp_path / "demo.db"
    counts = import_csv(repo / "data" / "demo_library.csv", db)
    assert counts["unparseable_dates"] == 0
    assert counts["rows"] == 8
    conn = sqlite3.connect(db)
    dq_dates = sorted(r[0] for r in conn.execute(
        "SELECT a.acquired_date FROM canonical_games g JOIN copies c ON c.canonical_game_id=g.id "
        "JOIN acquisitions a ON a.copy_id=c.id WHERE g.title='Demo Quest'"))
    conn.close()
    assert dq_dates == ["2025-01-15", "2025-06-01"]  # demo ISO dates stored unchanged
