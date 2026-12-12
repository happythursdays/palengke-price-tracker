import csv
import re
import subprocess
import sys
import tempfile
from datetime import date
from difflib import SequenceMatcher
from multiprocessing import Pool
from pathlib import Path

import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR

MONTHS = {m: i for i, m in enumerate(
    "January February March April May June July August September October November December".split(), 1)}
TARGET_ROW_HEIGHT = 22
PLAUSIBLE = (0.45, 2.2)
FIELDS = ["period_start", "period_end", "category", "commodity", "specification", "unit",
          "price_raw", "price", "flag", "file", "ocr_name", "name_score", "ocr_score"]

engine = None


def period_from_filename(name):
    pieces = re.findall(r"[A-Za-z]+|\d+", name.removesuffix(".pdf"))
    pieces = [p for p in pieces if p not in ("Weekly", "Average", "Price", "Prices")]
    if len(pieces) == 4:
        month, start_day, end_day, year = pieces
        return date(int(year), MONTHS[month], int(start_day)), date(int(year), MONTHS[month], int(end_day))
    if len(pieces) == 5:
        start_month, start_day, end_month, end_day, year = pieces
        return date(int(year), MONTHS[start_month], int(start_day)), date(int(year), MONTHS[end_month], int(end_day))
    start_month, start_day, start_year, end_month, end_day, year = pieces
    return date(int(start_year), MONTHS[start_month], int(start_day)), date(int(year), MONTHS[end_month], int(end_day))


def page_images(pdf_path, workdir):
    prefix = Path(workdir) / "page"
    subprocess.run(["pdfimages", "-j", str(pdf_path), str(prefix)], check=True)
    return sorted(Path(workdir).glob("page-*"))


def line_positions(mask, axis):
    hits = np.where(mask.sum(axis) > 0)[0]
    groups = []
    for x in hits:
        if groups and x - groups[-1][-1] <= 2:
            groups[-1].append(x)
        else:
            groups.append([x])
    return [int(np.mean(g)) for g in groups]


def table_grid(gray):
    ink = cv2.adaptiveThreshold(255 - gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY, 15, -2)
    horizontal = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (gray.shape[1] // 4, 1)))
    vertical = cv2.morphologyEx(ink, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, gray.shape[0] // 6)))
    rows = line_positions(horizontal, 1)
    columns = line_positions(vertical, 0)
    bands = [(top, bottom) for top, bottom in zip(rows, rows[1:]) if bottom - top >= 5]
    return bands, columns


def read_page(image_path):
    image = cv2.imread(str(image_path))
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    bands, columns = table_grid(gray)
    if len(columns) < 4 or len(bands) < 10:
        return []

    typical_height = np.median([b - t for t, b in bands])
    scale = max(1.0, TARGET_ROW_HEIGHT / typical_height)
    big = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    boxes = engine(big)[0] or []

    unit_x, price_x, right = columns[-3:]
    if len(columns) >= 5:
        left, spec_x = columns[-5], columns[-4]
    elif columns[0] < 0.1 * gray.shape[1]:
        left, spec_x = columns[0], (columns[0] + unit_x) // 2
    else:
        left, spec_x = 0, columns[0]
    rows = [{"name": [], "spec": [], "unit": [], "price": [], "scores": []} for _ in bands]
    cells = [image[top + 1:bottom - 1, price_x + 2:right - 1] for top, bottom in bands]
    for corners, text, score in boxes:
        xs = [p[0] / scale for p in corners]
        ys = [p[1] / scale for p in corners]
        cx, cy = sum(xs) / 4, sum(ys) / 4
        band = next((i for i, (t, b) in enumerate(bands) if t <= cy < b), None)
        if band is None or not left <= cx <= right:
            continue
        column = "name" if cx < spec_x else "spec" if cx < unit_x else "unit" if cx < price_x else "price"
        rows[band][column].append((min(xs), text))
        rows[band]["scores"].append(float(score))

    joined = [{k: " ".join(t for _, t in sorted(v)) if k != "scores" else v for k, v in r.items()} for r in rows]
    for row, cell in zip(joined, cells):
        row["cell"] = cell
    return joined


def reread_price(cell):
    if cell.size == 0:
        return None
    big = cv2.resize(cell, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC)
    pad = int(np.median(big))
    big = cv2.copyMakeBorder(big, 30, 30, 60, 60, cv2.BORDER_CONSTANT, value=(pad, pad, pad))
    boxes = engine(big)[0] or []
    text = " ".join(t for _, t, _ in sorted(boxes, key=lambda b: b[0][0][0]))
    return clean_price(text)[1] if text else None


def plausible(price, reference):
    return reference is None or PLAUSIBLE[0] <= price / reference <= PLAUSIBLE[1]


LOOKALIKES = str.maketrans({"O": "0", "o": "0", "D": "0", "T": "7", "I": "1", "l": "1", "|": "1",
                            "S": "5", "s": "5", "B": "8", "Z": "2", "z": "2", ":": ".", ",": "."})


def clean_price(text):
    text = text.replace(" ", "").translate(LOOKALIKES)
    if text in ("-", "--", "—"):
        return text, None
    digits = text.replace(".", "")
    if not digits.isdigit() or len(digits) < 3:
        return text, None
    value = float(digits[:-2] + "." + digits[-2:])
    return f"{value:.2f}", value


def is_heading(text):
    letters = [c for c in text if c.isalpha()]
    return len(letters) >= 3 and sum(c.isupper() for c in letters) / len(letters) > 0.8


def similarity(a, b):
    return SequenceMatcher(None, a.lower().replace(" ", ""), b.lower().replace(" ", "")).ratio()


def align(ocr_texts, template, threshold=0.4):
    n, m = len(ocr_texts), len(template)
    sim = [[similarity(t, f"{row['commodity']} {row['specification']}") for row in template] for t in ocr_texts]
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            best[i][j] = max(best[i + 1][j], best[i][j + 1], best[i + 1][j + 1] + sim[i][j] - threshold)
    pairs, i, j = {}, 0, 0
    while i < n and j < m:
        if best[i][j] == best[i + 1][j + 1] + sim[i][j] - threshold and sim[i][j] > threshold:
            pairs[i] = (j, sim[i][j])
            i, j = i + 1, j + 1
        elif best[i][j] == best[i + 1][j]:
            i += 1
        else:
            j += 1
    return pairs


def parse_scan(job):
    global engine
    pdf_path, templates = job
    if engine is None:
        engine = RapidOCR()
    start, end = period_from_filename(pdf_path.name)
    template_start = min(templates, key=lambda d: abs((date.fromisoformat(d) - start).days))
    template = templates[template_start]

    items = []
    with tempfile.TemporaryDirectory() as workdir:
        for image_path in page_images(pdf_path, workdir):
            for row in read_page(image_path):
                if not row["name"] or "COMMOD" in row["name"].upper().replace(" ", ""):
                    continue
                if not row["price"] and not row["unit"] and not row["spec"] and is_heading(row["name"]):
                    continue
                items.append(row)

    texts = [f"{r['name']} {r['spec']}".strip() for r in items]
    pairs = align(texts, template)
    records = []
    for i, row in enumerate(items):
        if i not in pairs:
            continue
        j, score = pairs[i]
        match = template[j]
        price_raw, price = clean_price(row["price"]) if row["price"] else ("-", None)
        reference = float(match["price"]) if match["price"] else None
        flags = []
        if row["price"] and (price is None or not plausible(price, reference)):
            second = reread_price(row["cell"])
            if second is not None and plausible(second, reference):
                price_raw, price = f"{second:.2f}", second
                flags.append("second_pass")
            elif price is None:
                flags.append("unreadable_price")
            else:
                flags.append("implausible_price")
        if score < 0.6:
            flags.append("uncertain_name")
        records.append({
            "period_start": start, "period_end": end, "category": match["category"],
            "commodity": match["commodity"], "specification": match["specification"], "unit": match["unit"],
            "price_raw": price_raw, "price": price, "flag": ";".join(flags),
            "file": pdf_path.name, "ocr_name": texts[i], "name_score": round(score, 2),
            "ocr_score": round(min(row["scores"]), 2) if row["scores"] else "",
        })
    skipped = len(items) - len(pairs)
    return pdf_path.name, records, skipped, template_start


def load_templates():
    templates = {}
    with open("raw_prices.csv", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            templates.setdefault(row["period_start"], []).append(row)
    return templates


folder = Path(sys.argv[1] if len(sys.argv) > 1 else "pdfs/weekly")
with open("inventory.csv", encoding="utf-8") as f:
    scans = [folder / r["file"] for r in csv.DictReader(f) if r["kind"] == "scan"]

templates = load_templates()
all_records = []
with Pool(2) as pool:
    for name, records, skipped, template_start in pool.imap_unordered(parse_scan, [(p, templates) for p in scans]):
        flagged = sum(1 for r in records if r["flag"])
        print(f"{name}: {len(records)} rows, {flagged} flagged, {skipped} unmatched (aligned to week of {template_start})")
        all_records.extend(records)

all_records.sort(key=lambda r: (r["period_start"], r["file"]))
with open("ocr_prices.csv", "w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, fieldnames=FIELDS)
    writer.writeheader()
    writer.writerows(all_records)

print(f"{len(all_records)} rows from {len(scans)} scans -> ocr_prices.csv")
