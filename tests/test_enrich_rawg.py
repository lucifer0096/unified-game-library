"""RAWG enrichment tests (issue #10) -- fake client only, no network, no real key."""

from pathlib import Path

import pytest

from ugl.backlog import pick_backlog
from ugl.enrich_rawg import enrich_ratings, score_from_rawg_result
from ugl.import_csv import import_csv
from ugl.ratings import best_owned, best_unplayed


class FakeRawgClient:
    """Search fixtures keyed by the exact library title."""

    def __init__(self, mapping):
        self.mapping = mapping
        self.calls = []

    def search(self, title, **kwargs):
        self.calls.append(title)
        return self.mapping.get(title, [])


def _setup(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    db = tmp_path / "l.db"
    import_csv(repo / "data" / "demo_library.csv", db)
    return db


def _fake_client():
    return FakeRawgClient({
        "Demo Quest": [{"id": 1, "name": "Demo Quest", "metacritic": 95, "rating": 4.8}],
        "Space Demo": [{"id": 2, "name": "Space Demo", "metacritic": 92, "rating": 4.6}],
        "Pixel Demo": [{"id": 3, "name": "Pixel Demo", "metacritic": None, "rating": 4.0}],
        "Racing Demo": [{"id": 4, "name": "Racing Demo", "metacritic": 70, "rating": 3.5}],
        "Hidden Object Demo": [{"id": 5, "name": "Completely Different Game", "metacritic": 99, "rating": 5.0}],
        "Cloud Demo": [],
        "Wishlist Demo": [{"id": 6, "name": "Wishlist Demo", "metacritic": None, "rating": None}],
    })


def test_score_from_rawg_result_sources():
    assert score_from_rawg_result({"metacritic": 88, "rating": 4.0}) == ("rawg_metacritic", 88.0)
    assert score_from_rawg_result({"metacritic": None, "rating": 4.0}) == ("rawg_rating", 80.0)
    assert score_from_rawg_result({"metacritic": None, "rating": None}) is None


def test_enrich_caches_and_reports_unmatched(tmp_path):
    db = _setup(tmp_path)
    client = _fake_client()
    report = enrich_ratings(db, client=client, delay=0)
    # matched + scored games cached; no score invented for unmatched/no-score games
    assert "Hidden Object Demo" in report["unmatched"]       # fuzzy match below threshold
    assert "Cloud Demo" in report["unmatched"]               # no results at all
    assert "Wishlist Demo" in report["no_score"]             # matched, but neither score present

    owned = {r["title"]: r for r in best_owned(db)}
    assert owned["Space Demo"]["rating"] == 92.0
    assert owned["Space Demo"]["rating_sources"] == ["rawg_metacritic"]
    assert owned["Pixel Demo"]["rating"] == 80.0
    assert owned["Pixel Demo"]["rating_sources"] == ["rawg_rating"]
    assert "Hidden Object Demo" not in owned


def test_enrich_is_resumable_and_respects_limit_and_dry_run(tmp_path):
    db = _setup(tmp_path)
    client = _fake_client()
    first = enrich_ratings(db, client=client, delay=0, limit=2)
    assert first["considered"] == 2
    assert len(client.calls) == 2

    second = enrich_ratings(db, client=client, delay=0)
    assert second["already_cached"] == first["enriched"]
    # cached games are not re-fetched
    assert client.calls.count("Demo Quest") == 1

    db2 = _setup(tmp_path / "dry")
    dry_client = _fake_client()
    dry = enrich_ratings(db2, client=dry_client, delay=0, dry_run=True)
    assert dry["dry_run"] is True
    assert dry["enriched"] > 0  # would-be enriched count
    assert best_owned(db2) == []  # but nothing was written


def test_missing_api_key_env_raises_clear_error(tmp_path, monkeypatch):
    db = _setup(tmp_path)
    monkeypatch.delenv("RAWG_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="RAWG_API_KEY is not set"):
        enrich_ratings(db, delay=0)


def test_rankings_use_enriched_ratings(tmp_path):
    db = _setup(tmp_path)
    enrich_ratings(db, client=_fake_client(), delay=0)

    owned_titles = [r["title"] for r in best_owned(db)]
    assert owned_titles[0] == "Demo Quest"    # 95, played but best owned
    assert owned_titles[1] == "Space Demo"    # 92

    unplayed_titles = [r["title"] for r in best_unplayed(db)]
    assert unplayed_titles[0] == "Space Demo"
    assert "Pixel Demo" in unplayed_titles
    assert "Racing Demo" not in unplayed_titles  # 8h playtime in demo data; also excluded from backlog picks

    picks = pick_backlog(db, time_available_hours=10)
    pick_titles = [p["title"] for p in picks]
    # rating-ranked, not alphabetical ties: enriched Space (92) > Pixel (80) > unrated Hidden Object
    assert pick_titles[0] == "Space Demo"
    assert pick_titles.index("Pixel Demo") < pick_titles.index("Hidden Object Demo")
    top = picks[0]
    assert top["rating"] == 92.0
