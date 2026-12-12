import csv
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

import pdfplumber

MONTHS = {m: i for i, m in enumerate(
    "January February March April May June July August September October November December".split(), 1)}
UNITS = {"kg", "pc", "L", "ml"}
MISSING = {"-", "n/a", "#DIV/0!"}
COLUMN_GAP = 8
FIELDS = ["period_start", "period_end", "category", "commodity", "specification",
          "unit", "price_raw", "price", "flag", "file"]


def parse_period(text):
    line = text.split("For the period of", 1)[1].splitlines()[0]
    pieces = re.findall(r"[A-Za-z]+|\d+", line)
    year = int(pieces.pop())
    start_month, start_day = pieces[0], pieces[1]
    end_month, end_day = (pieces[2], pieces[3]) if len(pieces) == 4 else (start_month, pieces[2])
    start_year = year - 1 if start_month == "December" and end_month == "January" else year
    return (date(start_year, MONTHS[start_month], int(start_day)),
            date(year, MONTHS[end_month], int(end_day)))


def row_bands(page):
    tops = sorted(e["top"] for e in page.edges if e["orientation"] == "h")
    borders = []
    for y in tops:
        if not borders or y - borders[-1] > 1.5:
            borders.append(y)
    return list(zip(borders, borders[1:]))


def words_by_band(page):
    bands = row_bands(page)
    grouped = [[] for _ in bands]
    for w in page.extract_words():
        middle = (w["top"] + w["bottom"]) / 2
        for i, (top, bottom) in enumerate(bands):
            if top <= middle < bottom:
                grouped[i].append(w)
                break
    return [g for g in grouped if g]


def is_price(token):
    token = token.rstrip("*")
    if token in MISSING:
        return True
    whole, dot, cents = token.replace(",", "").partition(".")
    return bool(dot) and whole.isdigit() and cents.isdigit() and len(cents) == 2


def find_price(words):
    by_x = sorted(words, key=lambda w: w["x0"])
    if len(by_x) >= 2 and is_price(by_x[-1]["text"]) and by_x[-2]["text"] in UNITS:
        return by_x[-2], by_x[-1]
    return None, None


def spec_boundary(bands):
    starts = Counter()
    for words in bands:
        unit, price = find_price(words)
        body = sorted((w for w in words if w is not unit and w is not price), key=lambda w: w["x0"])
        if len({round(w["top"]) for w in body}) != 1:
            continue
        for prev, w in zip(body, body[1:]):
            if w["x0"] - prev["x1"] > COLUMN_GAP:
                starts[round(w["x0"])] += 1
                break
    return starts.most_common(1)[0][0] if starts else None


def read_order(words):
    return " ".join(w["text"] for w in sorted(words, key=lambda w: (round(w["top"]), w["x0"])))


def parse_pdf(path):
    with pdfplumber.open(path) as pdf:
        text = "\n".join(p.extract_text() or "" for p in pdf.pages)
        pages = [words_by_band(p) for p in pdf.pages]

    start, end = parse_period(text)
    category = None
    records = []
    unparsed = []

    seen_header = False
    for bands in pages:
        boundary = spec_boundary(bands)
        in_table = seen_header
        for words in bands:
            line = read_order(words)
            if "COMMODITY" in line.split():
                in_table = seen_header = True
                continue
            if not in_table:
                continue
            if line.startswith(("Source:", "Note:", "Markets Covered")):
                break

            unit, price = find_price(words)
            if price is None:
                heading = line.removeprefix("x").strip()
                if heading.replace("&", "").replace("-", "").replace(" ", "").isupper():
                    category = heading
                else:
                    unparsed.append(line)
                continue

            body = [w for w in words if w is not unit and w is not price]
            if boundary is None:
                commodity, specification = read_order(body), ""
            else:
                commodity = read_order(w for w in body if w["x0"] < boundary - 3)
                specification = read_order(w for w in body if w["x0"] >= boundary - 3)

            raw = price["text"]
            value = raw.rstrip("*").replace(",", "")
            records.append({
                "period_start": start,
                "period_end": end,
                "category": category,
                "commodity": commodity,
                "specification": specification,
                "unit": unit["text"],
                "price_raw": raw,
                "price": None if value in MISSING else float(value),
                "flag": "asterisk" if raw.endswith("*") else ("excel_error" if value == "#DIV/0!" else ""),
                "file": path.name,
            })

    return records, unparsed


folder = Path(sys.argv[1] if len(sys.argv) > 1 else "pdfs/weekly")
inventory = {r["file"]: r["kind"] for r in csv.DictReader(open("inventory.csv", encoding="utf-8"))}

all_records = []
for pdf_path in sorted(folder.glob("*.pdf")):
    if inventory.get(pdf_path.name) != "text":
        continue
    records, unparsed = parse_pdf(pdf_path)
    all_records.extend(records)
    note = f"  unparsed: {unparsed}" if unparsed else ""
    print(f"{pdf_path.name}: {len(records)} rows{note}")

with open("raw_prices.csv", "w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(all_records)

print(f"{len(all_records)} rows -> raw_prices.csv")
