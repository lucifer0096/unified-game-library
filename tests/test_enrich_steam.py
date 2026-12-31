"""Steam enrichment tests (issue #10 update) -- fake client only, no network, no key."""

from pathlib import Path

from ugl.backlog import pick_backlog
from ugl.enrich_steam import enrich_ratings_steam, score_from_steam
from ugl.import_csv import import_csv
from ugl.ratings import best_owned, best_unplayed


class FakeSteamClient:
    """Search/details/reviews fixtures keyed by library title / appid."""

    def __init__(self, search, details, reviews):
        self._search = search
        self._details = details
        self._reviews = reviews
        self.search_calls = []

    def search(self, title):
        self.search_calls.append(title)
        return self._search.get(title, [])

    def appdetails(self, appid):
        return self._details.get(appid)

    def appreviews_summary(self, appid):
        return self._reviews.get(appid)


def _setup(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    db = tmp_path / "l.db"
    import_csv(repo / "data" / "demo_library.csv", db)
    return db


def _fake_client():
    return FakeSteamClient(
        search={
            "Demo Quest": [{"id": 10, "name": "Demo Quest"}],
            "Space Demo": [{"id": 20, "name": "Space Demo"}],
            "Pixel Demo": [{"id": 30, "name": "Pixel Demo"}],
            "Racing Demo": [{"id": 40, "name": "Racing Demo"}],
            "Hidden Object Demo": [{"id": 50, "name": "Completely Different Game"}],
            "Cloud Demo": [],
            "Wishlist Demo": [{"id": 60, "name": "Wishlist Demo"}],
        },
        details={
            10: {"metacritic": {"score": 95}},
            20: {"metacritic": {"score": 92}},
            30: {},  # no metacritic -> fall back to review percentage
            40: {"metacritic": {"score": 70}},
            60: {},
        },
        reviews={
            20: {"review_score_pct": 88, "total_reviews": 500},
            30: {"review_score_pct": 81, "total_reviews": 250},
            40: {"review_score_pct": 75, "total_reviews": 300},
            60: {"review_score_pct": 99, "total_reviews": 3},  # below min_reviews -> no_score
        },
    )


def test_score_from_steam_sources():
    assert score_from_steam({"metacritic": {"score": 88}}, {"review_score_pct": 50, "total_reviews": 100}) == (
        "steam_metacritic", 88.0)
    assert score_from_steam({}, {"review_score_pct": 81, "total_reviews": 250}) == ("steam_review_pct", 81.0)
    assert score_from_steam({}, {"review_score_pct": 99, "total_reviews": 3}) is None  # too few reviews
    assert score_from_steam(None, None) is None


def test_enrich_steam_caches_and_reports(tmp_path):
    db = _setup(tmp_path)
    client = _fake_client()
    report = enrich_ratings_steam(db, client=client, delay=0)
    assert "Hidden Object Demo" in report["unmatched"]
    assert "Cloud Demo" in report["unmatched"]
    assert "Wishlist Demo" in report["no_score"]

    owned = {r["title"]: r for r in best_owned(db)}
    assert owned["Space Demo"]["rating"] == 92.0
    assert owned["Space Demo"]["rating_sources"] == ["steam_metacritic"]  # metacritic preferred over 88% reviews
    assert owned["Pixel Demo"]["rating"] == 81.0
    assert owned["Pixel Demo"]["rating_sources"] == ["steam_review_pct"]
    assert "Hidden Object Demo" not in owned


def test_enrich_steam_resumable_limit_dry_run(tmp_path):
    db = _setup(tmp_path)
    client = _fake_client()
    first = enrich_ratings_steam(db, client=client, delay=0, limit=2)
    assert first["considered"] == 2
    second = enrich_ratings_steam(db, client=client, delay=0)
    assert second["already_cached"] == first["enriched"]
    assert client.search_calls.count("Demo Quest") == 1  # cached games not re-fetched

    db2 = _setup(tmp_path / "dry")
    dry = enrich_ratings_steam(db2, client=_fake_client(), delay=0, dry_run=True)
    assert dry["enriched"] > 0
    assert best_owned(db2) == []


def test_rankings_use_steam_enriched_ratings(tmp_path):
    db = _setup(tmp_path)
    enrich_ratings_steam(db, client=_fake_client(), delay=0)
    assert [r["title"] for r in best_owned(db)][:2] == ["Demo Quest", "Space Demo"]
    assert best_unplayed(db)[0]["title"] == "Space Demo"
    picks = pick_backlog(db, time_available_hours=10)
    assert picks[0]["title"] == "Space Demo"
    assert picks[0]["rating"] == 92.0
    assert picks[0]["rating_sources"] == ["steam_metacritic"]


def test_score_from_steam_search_metascore_fallback():
    # appdetails has no metacritic, but the storesearch item carries metascore
    assert score_from_steam({}, None, search_result={"metascore": "83"}) == ("steam_metacritic", 83.0)
    assert score_from_steam({}, {"review_score_pct": 70, "total_reviews": 50},
                            search_result={"metascore": "0"}) == ("steam_review_pct", 70.0)


def test_parse_page_review_summary_prefers_overall():
    from ugl.enrich_steam import parse_page_review_summary
    html = (
        "<span>98% of the 1,586 user reviews in the last 30 days are positive.</span>"
        "<span>98% of the 86,069 user reviews for this game are positive.</span>"
    )
    assert parse_page_review_summary(html) == {"review_score_pct": 98, "total_reviews": 86069}
    assert parse_page_review_summary("<p>no reviews here</p>") is None


def test_page_fallback_used_when_appreviews_blocked(tmp_path):
    class PageFallbackClient(FakeSteamClient):
        def appreviews_summary(self, appid):
            return None  # bot-walled endpoint

        def app_page_review_summary(self, appid):
            return {30: {"review_score_pct": 81, "total_reviews": 250}}.get(appid)

    db = _setup(tmp_path)
    base = _fake_client()
    client = PageFallbackClient(base._search, base._details, base._reviews)
    enrich_ratings_steam(db, client=client, delay=0)
    owned = {r["title"]: r for r in best_owned(db)}
    assert owned["Pixel Demo"]["rating"] == 81.0
    assert owned["Pixel Demo"]["rating_sources"] == ["steam_review_pct"]


def test_failed_attempts_are_not_retried(tmp_path):
    """Negative cache: unmatched/no_score games are skipped on later runs (window advances)."""
    db = _setup(tmp_path)
    client = _fake_client()
    first = enrich_ratings_steam(db, client=client, delay=0)
    calls_after_first = len(client.search_calls)
    assert first["enriched"] > 0
    # second run: everything either cached or recorded-failed -> no new searches
    second = enrich_ratings_steam(db, client=client, delay=0)
    assert len(client.search_calls) == calls_after_first
    assert second["considered"] == 0
    assert second["already_failed"] > 0
    # --retry-failed re-attempts them
    third = enrich_ratings_steam(db, client=client, delay=0, retry_failed=True)
    assert third["considered"] == second["already_failed"]
