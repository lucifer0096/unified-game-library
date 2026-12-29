"""Title normalisation and duplicate detection.

Normalises punctuation/case and common edition suffixes. Remaster/Remake are
kept explicit (not collapsed into the base title) so a remaster is not
auto-merged into the original.

Matching returns a confidence score. Below threshold goes to a review queue
(never auto-merged).
"""

from __future__ import annotations

import re
import sqlite3
from difflib import SequenceMatcher
from pathlib import Path

EDITION_TOKENS = {
    "deluxe", "goty", "complete", "definitive", "ultimate", "gold", "standard",
    "edition", "game", "of", "the", "year", "bundle", "collection",
}
# Explicit distinctions: do NOT remove these.
EXPLICIT_TOKENS = {"remaster", "remastered", "remake"}


def normalize_title(title: str) -> str:
    t = (title or "").lower().replace("&", " and ")
    t = re.sub(r"[^a-z0-9\s]", " ", t)
    toks = [tok for tok in t.split() if tok]
    # drop edition noise, but keep explicit remaster/remake tokens
    kept = [tok for tok in toks if tok in EXPLICIT_TOKENS or tok not in EDITION_TOKENS]
    # if we stripped everything, fall back to original tokens
    if not kept:
        kept = toks
    return " ".join(kept).strip()


def title_key(title: str) -> str:
    return normalize_title(title)


def similarity(a: str, b: str) -> float:
    ka, kb = title_key(a), title_key(b)
    if not ka or not kb:
        return 0.0
    if ka == kb:
        return 1.0
    return SequenceMatcher(None, ka, kb).ratio()


def match_score(a: str, b: str) -> float:
    """Confidence 0-100. Hard rule: remaster/remake distinction blocks merge."""
    ka, kb = title_key(a), title_key(b)
    a_has = {"remaster", "remastered", "remake"} & set(ka.split())
    b_has = {"remaster", "remastered", "remake"} & set(kb.split())
    if a_has != b_has:
        # explicit distinction (one is remaster/remake, other isn't or different)
        return min(50.0, similarity(a, b) * 100)
    return round(similarity(a, b) * 100, 1)


def classify_match(a: str, b: str, auto_threshold: float = 95.0, review_threshold: float = 80.0) -> dict:
    score = match_score(a, b)
    if score >= auto_threshold:
        decision = "auto_merge"
    elif score >= review_threshold:
        decision = "review"
    else:
        decision = "distinct"
    return {"a": a, "b": b, "score": score, "decision": decision}


def duplicate_report(db_path: str | Path) -> list[dict]:
    conn = sqlite3.connect(str(db_path))
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """SELECT g.title as canonical_title, c.platform, c.status, c.playtime_hours,
                  a.acquisition_source, a.acquired_date
           FROM canonical_games g
           JOIN copies c ON c.canonical_game_id=g.id
           LEFT JOIN acquisitions a ON a.copy_id=c.id
           ORDER BY g.title, c.platform"""
    ).fetchall()
    conn.close()
    grouped = {}
    for r in rows:
        k = r["canonical_title"]
        g = grouped.setdefault(k, {"canonical_game": k, "copies": []})
        g["copies"].append({
            "platform": r["platform"],
            "status": r["status"],
            "acquisition_source": r["acquisition_source"],
            "acquired_date": r["acquired_date"],
            "playtime_hours": r["playtime_hours"],
        })
    # only games that appear on multiple platforms/copies
    return [v for v in grouped.values() if len({c["platform"] for c in v["copies"]}) > 1]


def find_review_queue(titles: list[str], auto_threshold: float = 95.0, review_threshold: float = 80.0) -> list[dict]:
    queue = []
    for i in range(len(titles)):
        for j in range(i + 1, len(titles)):
            res = classify_match(titles[i], titles[j], auto_threshold, review_threshold)
            if res["decision"] == "review":
                queue.append(res)
    return queue
