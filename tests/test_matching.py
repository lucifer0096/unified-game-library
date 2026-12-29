from ugl.matching import normalize_title, classify_match, duplicate_report, find_review_queue
from ugl.import_csv import import_csv


def test_normalize_handles_edition_punctuation_case():
    assert normalize_title("The Witcher 3: Wild Hunt - Game of the Year Edition") == "witcher 3 wild hunt"
    assert normalize_title("SOME GAME (Deluxe Edition)") == "some"


def test_remaster_remake_distinction_explicit():
    # must NOT auto-merge
    r = classify_match("Dead Space", "Dead Space Remake")
    assert r["decision"] != "auto_merge"
    r2 = classify_match("Alan Wake", "Alan Wake Remastered")
    assert r2["decision"] != "auto_merge"


def test_tricky_pairs_that_must_merge():
    r = classify_match("The Witcher 3: Wild Hunt", "The Witcher 3 Wild Hunt")
    assert r["decision"] == "auto_merge"
    r2 = classify_match("Control Ultimate Edition", "Control")
    assert r2["decision"] in {"auto_merge", "review"}  # edition stripped


def test_pairs_that_must_not_merge():
    r = classify_match("Dead Space", "Dead Space 2")
    assert r["decision"] != "auto_merge"
    r = classify_match("Hades", "Hades II")
    assert r["decision"] != "auto_merge"


def test_review_queue_below_threshold():
    # Similar-ish but not identical -> may go to review/ distinct depending on score
    q = find_review_queue(["Control", "Control 2", "Alan Wake"], auto_threshold=99, review_threshold=50)
    # should return only review items (not auto_merge, not distinct)
    assert all(item["decision"] == "review" for item in q)


def test_duplicate_report(tmp_path):
    repo_db = tmp_path / "l.db"
    from pathlib import Path
    repo = Path(__file__).resolve().parents[1]
    import_csv(repo / "data" / "demo_library.csv", repo_db)
    report = duplicate_report(repo_db)
    # Demo Quest is on Steam and Epic
    assert len(report) == 1
    entry = report[0]
    assert entry["canonical_game"] == "Demo Quest"
    platforms = {c["platform"] for c in entry["copies"]}
    assert platforms == {"Steam", "Epic Games Store"}
    # has required fields
    c0 = entry["copies"][0]
    assert "acquisition_source" in c0 and "acquired_date" in c0 and "playtime_hours" in c0
