from pathlib import Path

from ugl.import_csv import import_csv
from ugl.ratings import cache_rating, best_owned, best_unplayed, best_free_claims, hidden_gems, best_by_genre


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


def test_composite_and_source_count_visible(tmp_path):
    db = _setup(tmp_path)
    cache_rating(db, _gid(db, "Demo Quest"), "source_a", 90)
    cache_rating(db, _gid(db, "Demo Quest"), "source_b", 80)
    cache_rating(db, _gid(db, "Racing Demo"), "obscure", 95)  # single source
    rows = best_owned(db)
    dq = next(r for r in rows if r["title"] == "Demo Quest")
    rd = next(r for r in rows if r["title"] == "Racing Demo")
    assert dq["rating"] == 85.0
    assert dq["source_count"] == 2
    assert rd["source_count"] == 1
    assert rd["low_confidence"] is True
    # every row has required fields
    for r in rows:
        for k in ["platforms", "date_added", "playtime_hours", "rating_sources", "source_count"]:
            assert k in r


def test_rankings(tmp_path):
    db = _setup(tmp_path)
    cache_rating(db, _gid(db, "Demo Quest"), "metacritic", 88)
    cache_rating(db, _gid(db, "Space Demo"), "metacritic", 92)
    cache_rating(db, _gid(db, "Pixel Demo"), "metacritic", 70)
    cache_rating(db, _gid(db, "Racing Demo"), "metacritic", 80)

    owned = best_owned(db)
    assert owned[0]["title"] == "Space Demo"
    unplayed = best_unplayed(db)
    titles = [r["title"] for r in unplayed]
    assert "Space Demo" in titles and "Demo Quest" not in titles  # Demo Quest has playtime
    free = best_free_claims(db)
    free_titles = [r["title"] for r in free]
    assert "Space Demo" in free_titles and "Pixel Demo" in free_titles
    gems = hidden_gems(db, min_rating=85, max_playtime=1.0)
    assert any(r["title"] == "Space Demo" for r in gems)
    by_genre = best_by_genre(db, {"racing": ["Racing Demo"], "space": ["Space Demo"]})
    assert by_genre["racing"][0]["title"] == "Racing Demo"
