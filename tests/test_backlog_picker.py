from pathlib import Path

from ugl.import_csv import import_csv
from ugl.ratings import cache_rating
from ugl.backlog import pick_backlog


def _setup(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    db = tmp_path / "l.db"
    import_csv(repo / "data" / "demo_library.csv", db)
    return db


def _gid(db, title):
    import sqlite3
    conn = sqlite3.connect(db)
    row = conn.execute("SELECT id FROM canonical_games WHERE title=?", (title,)).fetchone()
    conn.close()
    return row[0]


def test_picker_excludes_played_and_respects_filters(tmp_path):
    db = _setup(tmp_path)
    cache_rating(db, _gid(db, "Space Demo"), "m", 90)
    cache_rating(db, _gid(db, "Pixel Demo"), "m", 85)
    cache_rating(db, _gid(db, "Demo Quest"), "m", 95)  # has playtime > 0
    picks = pick_backlog(db, time_available_hours=5, min_rating=0)
    titles = [p["title"] for p in picks]
    assert "Demo Quest" not in titles  # already played
    # Cloud Demo is subscription_access, not owned -> excluded
    assert "Cloud Demo" not in titles
    # platform filter
    picks_epic = pick_backlog(db, time_available_hours=5, platform="GOG")
    assert all("GOG" in p["platforms"] for p in picks_epic)
    # min rating
    picks_hi = pick_backlog(db, time_available_hours=5, min_rating=89)
    assert all((p["rating"] or 0) >= 89 for p in picks_hi)


def test_score_breakdown_and_length_confidence(tmp_path):
    db = _setup(tmp_path)
    cache_rating(db, _gid(db, "Space Demo"), "m", 90)
    picks = pick_backlog(db, time_available_hours=2, length_map={"Space Demo": 2})
    assert picks
    p = picks[0]
    assert set(p["breakdown"].keys()) == {"rating", "length_fit", "genre_preference", "recency_added"}
    assert p["length_note"] == "~2h"
    # missing length lowers confidence
    picks2 = pick_backlog(db, time_available_hours=2, length_map={})
    p2 = [x for x in picks2 if x["title"] == "Space Demo"][0]
    assert "unknown length" in p2["length_note"]
    assert p2["breakdown"]["length_fit"] < p["breakdown"]["length_fit"]


def test_budget_changes_picks(tmp_path):
    """Sanity check: picks change sensibly when time budget changes."""
    db = _setup(tmp_path)
    cache_rating(db, _gid(db, "Space Demo"), "m", 90)
    cache_rating(db, _gid(db, "Pixel Demo"), "m", 88)
    # Space Demo is long, Pixel Demo short
    lengths = {"Space Demo": 20, "Pixel Demo": 2}
    short_budget = pick_backlog(db, time_available_hours=2, length_map=lengths)
    long_budget = pick_backlog(db, time_available_hours=25, length_map=lengths)
    # under short budget, Pixel Demo should rank above Space Demo
    short_titles = [p["title"] for p in short_budget]
    long_titles = [p["title"] for p in long_budget]
    assert short_titles.index("Pixel Demo") < short_titles.index("Space Demo")
    # under long budget, Space Demo becomes more viable (length fit improves)
    s_short = next(p for p in short_budget if p["title"] == "Space Demo")
    s_long = next(p for p in long_budget if p["title"] == "Space Demo")
    assert s_long["breakdown"]["length_fit"] > s_short["breakdown"]["length_fit"]
