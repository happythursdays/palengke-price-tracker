import sqlite3
from contextlib import closing
from datetime import timedelta

import pandas as pd
import streamlit as st

DB = "palengke.db"
NOCHE_BUENA = {
    "pork_liempo_local": ("Pork liempo", "Lechon kawali, inihaw"),
    "pork_kasim_local": ("Pork kasim", "Menudo, hamonado"),
    "chicken_whole": ("Whole chicken", "Pastel, macaroni salad"),
    "beef_brisket_local": ("Beef brisket", "Kaldereta"),
    "egg_white_medium": ("Eggs", "Leche flan"),
    "sugar_refined": ("Sugar", "Leche flan, desserts"),
    "spice_redonion_local": ("Red onion", "Almost every dish"),
    "veg_tomato": ("Tomato", "Spaghetti sauce, menudo"),
    "veg_carrots": ("Carrots", "Menudo, macaroni salad"),
    "veg_potato": ("Potato", "Menudo, potato salad"),
}
STEADY = {"Meat", "Poultry & Eggs", "Other Basic Commodities"}


def run(sql, params=()):
    with closing(sqlite3.connect(DB)) as con:
        return pd.read_sql_query(sql, con, params=params)


@st.cache_data
def items():
    return run("SELECT item_id, name, category, unit, note FROM items ORDER BY category, name")


@st.cache_data
def weeks():
    df = run("SELECT DISTINCT period_start, period_end FROM prices ORDER BY period_start")
    df["period_start"] = pd.to_datetime(df["period_start"])
    df["period_end"] = pd.to_datetime(df["period_end"])
    return df


@st.cache_data
def prices():
    df = run("""
        SELECT p.item_id, i.name, i.category, i.unit, p.period_start, p.price, p.source, p.flag, p.da_name,
               i.changed_on
        FROM prices p JOIN items i USING (item_id)
        ORDER BY p.item_id, p.period_start
    """)
    df["period_start"] = pd.to_datetime(df["period_start"])
    df["changed_on"] = pd.to_datetime(df["changed_on"])
    return df


def item_prices(item_id):
    df = prices()
    return df[df.item_id == item_id]


@st.cache_data
def built_on():
    return pd.Timestamp(run("SELECT value FROM meta WHERE key = 'built_on'").value.iloc[0])


def latest_week():
    return weeks().iloc[-1]


def price_on(item_id, week):
    df = prices()
    row = df[(df.item_id == item_id) & (df.period_start == week) & df.price.notna()]
    return None if row.empty else row.iloc[0]


def price_near(item_id, target, window_days=21):
    df = prices()
    df = df[(df.item_id == item_id) & df.price.notna()]
    df = df[(df.period_start - target).abs() <= timedelta(days=window_days)]
    if df.empty:
        return None
    return df.loc[(df.period_start - target).abs().idxmin()]


def week_change(week_now, week_before):
    df = prices()
    now = df[(df.period_start == week_now) & df.price.notna()].set_index("item_id")
    before = df[(df.period_start == week_before) & df.price.notna()].set_index("item_id")
    joined = now[["name", "category", "price", "changed_on"]].join(
        before[["price"]], rsuffix="_before", how="inner")
    joined["pct"] = 100 * (joined.price - joined.price_before) / joined.price_before
    joined["relisted"] = (joined.changed_on > week_before) & (joined.changed_on <= week_now)
    return joined.reset_index().sort_values("pct")


@st.cache_data
def versus_usual(days=365, min_weeks=20):
    df = prices().dropna(subset=["price"])
    end = df.period_start.max()
    window = df[df.period_start > end - timedelta(days=days)]
    window = window[window.changed_on.isna() | (window.period_start >= window.changed_on)]
    rows = []
    for item_id, g in window.groupby("item_id"):
        now = g[g.period_start == end]
        if now.empty or len(g) < min_weeks:
            continue
        price, usual = now.price.iloc[0], g.price.median()
        rows.append({"item_id": item_id, "name": g.name.iloc[0], "category": g.category.iloc[0],
                     "price": price, "usual": usual, "pct": 100 * (price / usual - 1),
                     "rank": 100 * (g.price < price).mean()})
    return pd.DataFrame(rows).sort_values("pct")


@st.cache_data
def weekly_swing():
    df = prices().dropna(subset=["price"]).sort_values(["item_id", "period_start"])
    df["before"] = df.groupby("item_id").price.shift()
    df["gap"] = df.groupby("item_id").period_start.diff().dt.days
    df = df[df.gap <= 8]
    return (100 * (df.price / df.before - 1).abs()).groupby(df.category).median()


def season(df, year):
    october = df[(df.period_start >= f"{year}-10-01") & (df.period_start <= f"{year}-10-31")]
    december = df[(df.period_start >= f"{year}-12-01") & (df.period_start <= f"{year}-12-24")]
    holidays = df[(df.period_start >= f"{year}-11-01") & (df.period_start <= f"{year + 1}-01-15")]
    return october, december, holidays


@st.cache_data
def noche_buena():
    df = prices().dropna(subset=["price"])
    df = df[df.item_id.isin(NOCHE_BUENA)]
    rows = []
    for year in sorted(df.period_start.dt.year.unique()):
        october, december, holidays = season(df, year)
        for item_id in NOCHE_BUENA:
            oct_prices = october[october.item_id == item_id].price
            dec_prices = december[december.item_id == item_id].price
            item_holidays = holidays[holidays.item_id == item_id]
            if oct_prices.empty or dec_prices.empty:
                continue
            rows.append({"year": year, "item_id": item_id,
                         "pct": 100 * (dec_prices.mean() / oct_prices.mean() - 1),
                         "peak": item_holidays.loc[item_holidays.price.idxmax(), "period_start"]})
    result = pd.DataFrame(rows)
    complete = result.groupby("year").item_id.nunique()
    keep = complete[complete == complete.max()].index[-2:]
    return result[result.year.isin(keep)]


@st.cache_data
def pipeline_counts():
    return run("""
        SELECT
            (SELECT COUNT(*) FROM reports) AS reports,
            (SELECT COUNT(*) FROM reports WHERE kind = 'text') AS text_reports,
            (SELECT COUNT(*) FROM reports WHERE kind = 'scan') AS scan_reports,
            (SELECT COUNT(*) FROM prices) AS rows,
            (SELECT COUNT(*) FROM name_map) AS names,
            (SELECT COUNT(*) FROM items) AS items,
            (SELECT COUNT(*) FROM prices WHERE source = 'ocr') AS ocr_rows,
            (SELECT COUNT(price) FROM prices WHERE source = 'ocr') AS ocr_usable,
            (SELECT COUNT(*) FROM prices WHERE flag LIKE '%implausible%' OR flag LIKE '%unreadable%'
                OR flag LIKE '%spike%') AS set_aside
    """).iloc[0]


@st.cache_data
def report_kinds():
    df = run("SELECT period_start, kind FROM reports WHERE period_start IS NOT NULL ORDER BY period_start")
    df["period_start"] = pd.to_datetime(df["period_start"])
    return df


@st.cache_data
def spike_rates():
    return run("""
        WITH readings AS (
            SELECT item_id, period_start, source,
                   CASE WHEN flag LIKE '%spike%' THEN CAST(price_raw AS REAL) ELSE price END AS value
            FROM prices
            WHERE price IS NOT NULL OR flag LIKE '%spike%'
        ), seq AS (
            SELECT source, value,
                   LAG(value) OVER w AS prev, LEAD(value) OVER w AS next,
                   LAG(period_start) OVER w AS prev_week, LEAD(period_start) OVER w AS next_week
            FROM readings
            WINDOW w AS (PARTITION BY item_id ORDER BY period_start)
        )
        SELECT source,
               COUNT(*) AS checked,
               SUM(ABS(prev - next) / ((prev + next) / 2.0) < 0.2
                   AND MIN(ABS(value - prev) / prev, ABS(value - next) / next) > 0.25) AS spikes
        FROM seq
        WHERE prev IS NOT NULL AND next IS NOT NULL
          AND julianday(next_week) - julianday(prev_week) <= 21
        GROUP BY source
    """).set_index("source")


@st.cache_data
def name_history(item_id):
    return run("""
        SELECT da_name, MIN(period_start) AS first, MAX(period_start) AS last
        FROM prices WHERE item_id = ?
        GROUP BY da_name ORDER BY first
    """, (item_id,))


def missing_weeks(start, end):
    known = set(weeks().period_start)
    gaps = []
    week = start
    while week <= end:
        if week not in known:
            gaps.append(week)
        week += timedelta(days=7)
    return gaps
