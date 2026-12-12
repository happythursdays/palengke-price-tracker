import csv
import sqlite3
from datetime import date
from pathlib import Path

DB = Path("palengke.db")
RICE_NAMES = {"Basmati", "Glutinous", "Japonica/Jasponica", "Other Special Rice",
              "Premium", "Regular Milled", "Special", "Well Milled"}

SCHEMA = """
CREATE TABLE items (
    item_id  TEXT PRIMARY KEY,
    name     TEXT NOT NULL,
    category TEXT NOT NULL,
    unit     TEXT NOT NULL,
    note     TEXT,
    changed_on TEXT
);

CREATE TABLE name_map (
    rice_origin   TEXT NOT NULL,
    commodity     TEXT NOT NULL,
    specification TEXT NOT NULL,
    item_id       TEXT NOT NULL REFERENCES items(item_id),
    PRIMARY KEY (rice_origin, commodity, specification)
);

CREATE TABLE reports (
    file         TEXT PRIMARY KEY,
    kind         TEXT NOT NULL,
    period_start TEXT,
    period_end   TEXT,
    rows_parsed  INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE prices (
    item_id      TEXT NOT NULL REFERENCES items(item_id),
    period_start TEXT NOT NULL,
    period_end   TEXT NOT NULL,
    price        REAL,
    price_raw    TEXT NOT NULL,
    da_name      TEXT NOT NULL,
    source       TEXT NOT NULL CHECK (source IN ('text', 'ocr')),
    flag         TEXT,
    file         TEXT NOT NULL REFERENCES reports(file),
    PRIMARY KEY (item_id, period_start)
);

CREATE INDEX prices_by_week ON prices(period_start);

CREATE TABLE meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def read(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def rice_origin(row):
    if row["commodity"] not in RICE_NAMES:
        return ""
    category = row["category"]
    if category == "LOCAL COMMERCIAL RICE":
        return "local"
    if category in ("IMPORTED COMMERCIAL RICE", "RICE-FOR-ALL"):
        return "imported"
    if category == "KADIWA RICE-FOR-ALL":
        return "kadiwa"
    return ""


DB.unlink(missing_ok=True)
con = sqlite3.connect(DB)
con.executescript(SCHEMA)

items = read("items.csv")
name_map = read("name_map.csv")
inventory = read("inventory.csv")
raw = [dict(r, source="text") for r in read("raw_prices.csv")]
if Path("ocr_prices.csv").exists():
    raw += [dict(r, source="ocr") for r in read("ocr_prices.csv")]

con.executemany("INSERT INTO items VALUES (:item_id, :name, :category, :unit, :note, :changed_on)",
                [dict(i, changed_on=i["changed_on"] or None) for i in items])
con.executemany("INSERT INTO name_map VALUES (:rice_origin, :commodity, :specification, :item_id)", name_map)
con.executemany("INSERT INTO reports (file, kind) VALUES (:file, :kind)", inventory)

lookup = {(m["rice_origin"], m["commodity"], m["specification"]): m["item_id"] for m in name_map}
unmapped = {}
duplicates = []

for row in raw:
    key = (rice_origin(row), row["commodity"], row["specification"])
    item_id = lookup.get(key)
    if item_id is None:
        unmapped[key] = unmapped.get(key, 0) + 1
        continue
    rejected = any(f in row["flag"] for f in ("implausible_price", "unreadable_price"))
    price = None if rejected or not row["price"] else float(row["price"])
    try:
        con.execute(
            "INSERT INTO prices VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (item_id, row["period_start"], row["period_end"], price, row["price_raw"],
             " · ".join(part for part in (row["commodity"], row["specification"]) if part),
             row["source"], row["flag"] or None, row["file"]),
        )
    except sqlite3.IntegrityError:
        duplicates.append((item_id, row["period_start"], row["file"]))

spikes = con.execute("""
    WITH seq AS (
        SELECT rowid AS id, source, price,
               LAG(price) OVER w AS prev, LEAD(price) OVER w AS next,
               LAG(period_start) OVER w AS prev_week, LEAD(period_start) OVER w AS next_week
        FROM prices WHERE price IS NOT NULL
        WINDOW w AS (PARTITION BY item_id ORDER BY period_start)
    )
    SELECT id FROM seq
    WHERE source = 'ocr' AND prev IS NOT NULL AND next IS NOT NULL
      AND julianday(next_week) - julianday(prev_week) <= 21
      AND ABS(prev - next) / ((prev + next) / 2.0) < 0.2
      AND MIN(ABS(price - prev) / prev, ABS(price - next) / next) > 0.25
""").fetchall()
con.executemany("""
    UPDATE prices SET price = NULL,
        flag = COALESCE(flag || ';', '') || 'neighbor_spike'
    WHERE rowid = ?
""", spikes)

con.execute("""
    UPDATE reports SET
        period_start = (SELECT MIN(period_start) FROM prices WHERE prices.file = reports.file),
        period_end   = (SELECT MAX(period_end) FROM prices WHERE prices.file = reports.file),
        rows_parsed  = (SELECT COUNT(*) FROM prices WHERE prices.file = reports.file)
""")
con.execute("INSERT INTO meta VALUES ('built_on', ?)", (date.today().isoformat(),))
con.commit()

prices = con.execute("SELECT COUNT(*), COUNT(price) FROM prices").fetchone()
weeks = con.execute("SELECT COUNT(DISTINCT period_start) FROM prices").fetchone()[0]
print(f"{prices[0]} prices ({prices[1]} with a value) for {len(items)} items over {weeks} weeks -> {DB}")
print(f"{len(spikes)} OCR prices set aside as one-week spikes")
for key, count in unmapped.items():
    print(f"unmapped ({count}x): {key}  -> add it to name_map.csv")
for d in duplicates:
    print(f"duplicate: {d}")
con.close()
