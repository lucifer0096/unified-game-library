"""Importers for user-supplied exports/receipts (no credential scraping).

Supported formats (CSV, user-supplied):
- epic_transactions.csv: Epic Games Store transaction history export/receipt CSV.
  Expected columns: title, acquired_date (or date), price_paid, currency.
  Where to get: Epic account -> Transactions/ purchase history; export/copy to CSV.
- gog_library.csv: GOG library/order export.
  Expected columns: title, acquired_date (or order_date), price_paid, currency.
  Where to get: GOG account -> Orders / library export; save as CSV.
- ea_library.csv: EA app/library export.
  Expected columns: title, acquired_date (optional), price_paid, currency.
  Where to get: EA account order history/library; export/copy to CSV.
- legacy_games.csv: Legacy Games library/export.
  Expected columns: title, acquired_date (optional), status (owned/unredeemed_code).
  Where to get: Legacy Games launcher/library; export/copy to CSV.
- luna_library.csv: Amazon Luna library export.
  Expected columns: title, acquired_date (optional), entitlement (purchased/prime_included).
  Where to get: Amazon Luna library; export/copy to CSV.
- prime_gaming_claims.csv: Prime Gaming claim history.
  Expected columns: title, redeemed_platform (Epic Games Store/GOG/...), acquired_date, code_status (redeemed/unredeemed).
  Where to get: Amazon Prime Gaming claim history; export/copy to CSV.

Rules:
- Receipt dates -> acquired_date with date_source=receipt.
- Export-only rows with no date -> date_source=first_seen_snapshot, confidence=unknown.
- Prime Gaming rows map to the redeemed platform copy with acquisition_source=prime_gaming.
- Luna prime_included -> subscription_access; purchased Luna -> owned.
- Unredeemed codes -> status=unredeemed_code (never owned). Code values are never stored.
"""

from __future__ import annotations

import csv
from pathlib import Path

from .dates import is_unparseable_date, normalize_acquired_date
from .db import init_db
from .import_csv import normalize_title, _f, _s


def _title_of(row):
    """Title column under any of the known export spellings."""
    for key in ("title", "game", "name", "Game", "Title", "game_name"):
        val = _s(row.get(key))
        if val:
            return val
    return None


def _date_fields(row, receipt: bool):
    """Return (iso_date_or_None, date_source, date_confidence, unparseable).

    Known store formats are normalised to ISO YYYY-MM-DD at import time.
    A present-but-unrecognised date stores NULL (never guessed), keeps the
    receipt/source semantics with confidence=unknown, and is flagged so the
    caller can count it in the import summary.
    """
    raw = (
        _s(row.get("acquired_date")) or _s(row.get("date")) or _s(row.get("order_date"))
        or _s(row.get("purchase_date")) or _s(row.get("transaction_date")) or _s(row.get("license_date"))
    )
    date = normalize_acquired_date(raw)
    source = "receipt" if receipt else "csv"
    if date:
        return date, source, "exact", False
    if is_unparseable_date(raw):
        return None, (source if receipt else "first_seen_snapshot"), "unknown", True
    return None, "first_seen_snapshot", "unknown", False


def _upsert_game_copy(conn, *, title, platform, status, playtime_hours=0.0, notes=None):
    norm = normalize_title(title)
    row = conn.execute("SELECT id FROM canonical_games WHERE normalized_title=?", (norm,)).fetchone()
    if row:
        game_id = int(row["id"])
    else:
        cur = conn.execute("INSERT INTO canonical_games (title, normalized_title) VALUES (?,?)", (title, norm))
        game_id = int(cur.lastrowid)
    row = conn.execute(
        "SELECT id FROM copies WHERE canonical_game_id=? AND platform=? AND status=?",
        (game_id, platform, status),
    ).fetchone()
    if row:
        copy_id = int(row["id"])
        conn.execute("UPDATE copies SET playtime_hours=MAX(playtime_hours, ?), notes=COALESCE(?, notes) WHERE id=?",
                     (playtime_hours, notes, copy_id))
    else:
        cur = conn.execute(
            "INSERT INTO copies (canonical_game_id, platform, status, playtime_hours, notes) VALUES (?,?,?,?,?)",
            (game_id, platform, status, playtime_hours, notes),
        )
        copy_id = int(cur.lastrowid)
    return copy_id


def _add_acquisition(conn, *, copy_id, source, date, date_source, date_confidence, price_paid, currency):
    conn.execute(
        """INSERT INTO acquisitions (copy_id, acquisition_source, acquired_date, date_source, date_confidence, price_paid, currency)
           VALUES (?,?,?,?,?,?,?)""",
        (copy_id, source, date, date_source, date_confidence, price_paid, currency),
    )


def _import_simple(csv_path, db_path, *, platform, source, receipt=True, default_status="owned"):
    conn = init_db(db_path)
    n = 0
    bad_dates = 0
    with Path(csv_path).open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            title = _title_of(row)
            if not title:
                continue
            status = (_s(row.get("status")) or default_status).lower()
            if status not in {"owned", "subscription_access", "unredeemed_code", "wishlist"}:
                status = default_status
            date, ds, conf, bad_date = _date_fields(row, receipt=receipt)
            bad_dates += int(bad_date)
            copy_id = _upsert_game_copy(conn, title=title, platform=platform, status=status)
            row_source = (_s(row.get("acquisition_source")) or "").lower() or source
            _add_acquisition(conn, copy_id=copy_id, source=row_source, date=date, date_source=ds, date_confidence=conf,
                             price_paid=_f(row.get("price_paid")), currency=_s(row.get("currency")))
            n += 1
    conn.commit(); conn.close()
    return {"rows": n, "platform": platform, "unparseable_dates": bad_dates}


def import_steam_licenses(csv_path, db_path):
    """Steam licenses export (e.g. account licenses CSV with '17 May, 2024' dates)."""
    return _import_simple(csv_path, db_path, platform="Steam", source="purchase", receipt=True)


def import_epic_transactions(csv_path, db_path):
    return _import_simple(csv_path, db_path, platform="Epic Games Store", source="purchase", receipt=True)


def import_gog_library(csv_path, db_path):
    return _import_simple(csv_path, db_path, platform="GOG", source="purchase", receipt=True)


def import_ea_library(csv_path, db_path):
    return _import_simple(csv_path, db_path, platform="EA", source="purchase", receipt=True)


def import_legacy_games(csv_path, db_path):
    """Legacy Games library. status may be owned or unredeemed_code. Codes are never stored."""
    conn = init_db(db_path)
    n = 0
    bad_dates = 0
    with Path(csv_path).open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            title = _title_of(row)
            if not title:
                continue
            status = (_s(row.get("status")) or "owned").lower()
            if status != "unredeemed_code":
                status = "owned"
            date, ds, conf, bad_date = _date_fields(row, receipt=False)
            bad_dates += int(bad_date)
            copy_id = _upsert_game_copy(conn, title=title, platform="Legacy Games", status=status)
            # Never store code values.
            _add_acquisition(conn, copy_id=copy_id, source="prime_gaming" if _s(row.get("acquisition_source")) == "prime_gaming" else "purchase",
                             date=date, date_source=ds, date_confidence=conf,
                             price_paid=_f(row.get("price_paid")), currency=_s(row.get("currency")))
            n += 1
    conn.commit(); conn.close()
    return {"rows": n, "platform": "Legacy Games", "unparseable_dates": bad_dates}


def import_luna_library(csv_path, db_path):
    """Luna library. prime_included -> subscription_access; purchased -> owned."""
    conn = init_db(db_path)
    n = 0
    bad_dates = 0
    with Path(csv_path).open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            title = _title_of(row)
            if not title:
                continue
            entitlement = (_s(row.get("entitlement")) or "prime_included").lower()
            if entitlement == "purchased":
                status, source = "owned", "purchase"
            else:
                status, source = "subscription_access", "prime_included"
            date, ds, conf, bad_date = _date_fields(row, receipt=False)
            bad_dates += int(bad_date)
            copy_id = _upsert_game_copy(conn, title=title, platform="Amazon Luna", status=status)
            _add_acquisition(conn, copy_id=copy_id, source=source, date=date, date_source=ds, date_confidence=conf,
                             price_paid=_f(row.get("price_paid")), currency=_s(row.get("currency")))
            n += 1
    conn.commit(); conn.close()
    return {"rows": n, "platform": "Amazon Luna", "unparseable_dates": bad_dates}


def import_prime_gaming_claims(csv_path, db_path):
    """Prime Gaming claim history. Maps to redeemed platform; acquisition_source=prime_gaming.
    Unredeemed codes become unredeemed_code (never owned). Code values are never stored."""
    conn = init_db(db_path)
    n = 0
    bad_dates = 0
    with Path(csv_path).open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            title = _title_of(row)
            if not title:
                continue
            redeemed_platform = _s(row.get("redeemed_platform")) or "Unknown"
            code_status = (_s(row.get("code_status")) or "redeemed").lower()
            status = "unredeemed_code" if code_status == "unredeemed" else "owned"
            date, ds, conf, bad_date = _date_fields(row, receipt=True)
            bad_dates += int(bad_date)
            copy_id = _upsert_game_copy(conn, title=title, platform=redeemed_platform, status=status)
            _add_acquisition(conn, copy_id=copy_id, source="prime_gaming", date=date, date_source=ds, date_confidence=conf,
                             price_paid=0.0, currency=_s(row.get("currency")) or "USD")
            n += 1
    conn.commit(); conn.close()
    return {"rows": n, "platform": "prime_gaming_claims", "unparseable_dates": bad_dates}
