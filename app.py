"""Unified Game Library dashboard (v1).

Demo mode is the default (loads data/demo_library.csv). Real data loads only
from a local gitignored path (data/private/library.db or UGL_DB_PATH). No
network calls.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

import pandas as pd
import streamlit as st

import sys
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))
from ugl.import_csv import import_csv
from ugl.ratings import ranked_library

ROOT = Path(__file__).resolve().parent
DEMO_CSV = ROOT / "data" / "demo_library.csv"
DEMO_DB = ROOT / "data" / "demo_library.db"
PRIVATE_DB = ROOT / "data" / "private" / "library.db"


def get_db_path() -> Path:
    env = os.environ.get("UGL_DB_PATH")
    if env:
        p = Path(env)
        if p.exists():
            return p
    if PRIVATE_DB.exists():
        return PRIVATE_DB
    # demo default: build from demo CSV (cached file in gitignored? db is gitignored by *.db)
    import_csv(DEMO_CSV, DEMO_DB)
    return DEMO_DB


def load_df(db_path: Path) -> pd.DataFrame:
    conn = sqlite3.connect(str(db_path))
    df = pd.read_sql_query(
        """SELECT g.title, c.platform, c.status, c.playtime_hours,
                  a.acquisition_source, a.acquired_date, a.date_source, a.date_confidence,
                  a.price_paid, a.currency
           FROM canonical_games g
           JOIN copies c ON c.canonical_game_id=g.id
           LEFT JOIN acquisitions a ON a.copy_id=c.id""",
        conn,
    )
    conn.close()
    return df


def main():
    st.set_page_config(page_title="Unified Game Library", page_icon="🎮", layout="wide")
    st.title("🎮 Unified Game Library")
    st.caption("Demo mode by default. Real data loads only from local gitignored paths (data/private/library.db or UGL_DB_PATH). No network calls.")

    db_path = get_db_path()
    mode = "demo" if db_path == DEMO_DB else "local-private"
    st.info(f"Mode: {mode} | Source: {db_path.name}")

    df = load_df(db_path)
    if df.empty:
        st.warning("No data.")
        return

    owned = df[df["status"] == "owned"]
    unplayed = owned[(owned["playtime_hours"].fillna(0) == 0)]
    stores = owned["platform"].nunique()
    total_hours = float(owned["playtime_hours"].fillna(0).sum())
    dup_titles = owned.groupby("title")["platform"].nunique()
    duplicates = int((dup_titles > 1).sum())
    # demo vocabulary (prime_gaming/epic_free_claim/gog_giveaway) plus the real
    # extracted-store vocabulary (complimentary / amazon prime / free (gog) / amazon luna)
    free_mask = owned["acquisition_source"].isin(
        ["prime_gaming", "epic_free_claim", "gog_giveaway", "complimentary", "amazon prime", "free (gog)", "amazon luna"]
    )
    # free-claim value unknown in demo (price paid 0); show count
    free_claims = int(owned[free_mask]["title"].nunique())

    c1, c2, c3, c4, c5, c6 = st.columns(6)
    c1.metric("Owned copies", len(owned))
    c2.metric("Stores", stores)
    c3.metric("Duplicates", duplicates)
    c4.metric("Unplayed", int(unplayed["title"].nunique()))
    c5.metric("Total hours", f"{total_hours:.1f}")
    c6.metric("Free claims", free_claims)

    st.subheader("Added timeline")
    tdf = df.dropna(subset=["acquired_date"]).copy()
    if not tdf.empty:
        tdf["month"] = pd.to_datetime(tdf["acquired_date"], errors="coerce").dt.to_period("M").astype(str)
        by = tdf.groupby(["month", "platform", "acquisition_source", "date_confidence"]).size().reset_index(name="count")
        st.dataframe(by, use_container_width=True, hide_index=True)
        st.caption("Date confidence shown per row (exact/unknown).")
        st.bar_chart(tdf.groupby("month").size())
    else:
        st.caption("No acquired dates available.")

    st.subheader("Playtime")
    p = owned.sort_values("playtime_hours", ascending=False)[["title","platform","playtime_hours","acquisition_source"]]
    st.write("Most played")
    st.dataframe(p.head(10), use_container_width=True, hide_index=True)
    st.write("Never played")
    st.dataframe(unplayed[["title","platform","acquisition_source","acquired_date"]].head(10), use_container_width=True, hide_index=True)
    byp = owned.groupby("platform")["playtime_hours"].sum().reset_index()
    st.bar_chart(byp.set_index("platform"))
    # cost per hour where price known
    cph = owned.copy()
    cph["price_paid"] = pd.to_numeric(cph["price_paid"], errors="coerce")
    cph = cph[(cph["price_paid"] > 0) & (cph["playtime_hours"] > 0)]
    if not cph.empty:
        cph["cost_per_hour"] = (cph["price_paid"] / cph["playtime_hours"]).round(2)
        st.write("Cost per hour (where price known)")
        st.dataframe(cph[["title","platform","price_paid","currency","playtime_hours","cost_per_hour"]], use_container_width=True, hide_index=True)

    st.subheader("Best owned (by rating)")
    ranked = pd.DataFrame(ranked_library(db_path))
    if not ranked.empty and ranked["rating"].notna().any():
        ranked = ranked[ranked["rating"].notna()].sort_values(["rating","source_count"], ascending=False)
        st.dataframe(ranked[["title","platforms","date_added","playtime_hours","rating","rating_sources","source_count","low_confidence"]], use_container_width=True, hide_index=True)
        st.caption("Composite 0-100. source_count/low_confidence visible so single-source ratings do not silently outrank broadly reviewed titles.")
    else:
        st.caption("No cached ratings yet. Add ratings to the ratings_cache table to populate this section.")

    st.subheader("Library")
    lib = df.copy()
    lib["price"] = lib.apply(lambda r: f"{r['price_paid']} {r['currency']}" if pd.notna(r.get('price_paid')) and str(r.get('currency','')).strip() else "", axis=1)
    st.dataframe(lib[["title","platform","status","acquisition_source","acquired_date","playtime_hours","price"]], use_container_width=True, hide_index=True)


if __name__ == "__main__":
    main()
