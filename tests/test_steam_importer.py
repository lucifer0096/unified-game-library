import json
import sqlite3
from pathlib import Path

import pytest

from ugl.import_steam import import_steam_payload, import_from_env


FIXTURE = Path(__file__).parent / "fixtures" / "steam_owned.json"


def load_fixture():
    return json.loads(FIXTURE.read_text())


def test_import_steam_payload_snapshots_and_playtime(tmp_path):
    db = tmp_path / "lib.db"
    payload = load_fixture()
    counts = import_steam_payload(payload, db)
    assert counts["games_seen"] == 2
    assert counts["copies"] == 2

    conn = sqlite3.connect(db)
    conn.row_factory = sqlite3.Row

    # playtime stored in minutes and displayed in hours (125 min = 2.083h)
    row = conn.execute("SELECT playtime_hours, notes FROM copies WHERE platform='Steam' AND canonical_game_id=(SELECT id FROM canonical_games WHERE normalized_title='dota 2')").fetchone()
    assert row["playtime_hours"] == pytest.approx(2.083, abs=0.01)
    assert "last_played=" in (row["notes"] or "")

    # last_played kept separate from acquired_date
    acq = conn.execute(
        """SELECT acquired_date, date_source, date_confidence FROM acquisitions a
           JOIN copies c ON c.id=a.copy_id
           JOIN canonical_games g ON g.id=c.canonical_game_id
           WHERE g.normalized_title='dota 2'"""
    ).fetchone()
    assert acq["acquired_date"] is None
    assert acq["date_source"] == "first_seen_snapshot"
    assert acq["date_confidence"] == "unknown"

    # snapshot recorded
    snap = conn.execute("SELECT source, payload_summary FROM snapshots").fetchone()
    assert snap["source"] == "steam_api"
    assert '"game_count": 2' in snap["payload_summary"]
    conn.close()


def test_private_profile_raises(tmp_path):
    db = tmp_path / "lib.db"
    with pytest.raises(ValueError) as e:
        import_steam_payload({"response": {}}, db)
    msg = str(e.value).lower()
    assert "private" in msg or "unavailable" in msg
    assert "fake zero" in msg


def test_empty_response_raises(tmp_path):
    db = tmp_path / "lib.db"
    with pytest.raises(ValueError):
        import_steam_payload({}, db)


def test_import_from_env_uses_env_and_fetcher(tmp_path, monkeypatch):
    db = tmp_path / "lib.db"
    monkeypatch.setenv("STEAM_API_KEY", "SECRET")
    monkeypatch.setenv("STEAM_ID", "123")

    called = {}

    def fake_fetcher(url):
        called["url"] = url
        return load_fixture()

    counts = import_from_env(db, fetcher=fake_fetcher)
    assert counts["games_seen"] == 2
    # key was used in URL but never logged; we just ensure call happened
    assert "key=SECRET" in called["url"]
    assert "steamid=123" in called["url"]
