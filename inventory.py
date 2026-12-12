import csv
import sys
from pathlib import Path

import pdfplumber

folder = Path(sys.argv[1] if len(sys.argv) > 1 else "pdfs/weekly")
rows = []

for pdf_path in sorted(folder.glob("*.pdf")):
    with pdfplumber.open(pdf_path) as pdf:
        chars = sum(len(page.chars) for page in pdf.pages)
        pages = len(pdf.pages)
        producer = pdf.metadata.get("Producer", "")
    kind = "text" if chars > 500 else "scan"
    rows.append({"file": pdf_path.name, "kind": kind, "pages": pages, "chars": chars, "producer": producer})

with open("inventory.csv", "w", newline="", encoding="utf-8") as f:
    writer = csv.DictWriter(f, fieldnames=["file", "kind", "pages", "chars", "producer"])
    writer.writeheader()
    writer.writerows(rows)

text = sum(r["kind"] == "text" for r in rows)
print(f"{len(rows)} files: {text} text, {len(rows) - text} scan -> inventory.csv")
