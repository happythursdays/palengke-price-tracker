import time
from pathlib import Path
from urllib.parse import urljoin

import requests
from bs4 import BeautifulSoup

PAGE = "https://www.da.gov.ph/price-monitoring/"
OUT = Path("pdfs/weekly")
HEADERS = {"User-Agent": "Mozilla/5.0 (student portfolio project; weekly price archive)"}

OUT.mkdir(parents=True, exist_ok=True)
session = requests.Session()
session.headers.update(HEADERS)

html = session.get(PAGE, timeout=30).text
soup = BeautifulSoup(html, "html.parser")

links = []
for a in soup.find_all("a", href=True):
    href = urljoin(PAGE, a["href"])
    name = href.rsplit("/", 1)[-1]
    if name.lower().endswith(".pdf") and name.startswith("Weekly-Average-Price") and href not in links:
        links.append(href)

print(f"found {len(links)} weekly PDFs")

new = 0
for href in links:
    target = OUT / href.rsplit("/", 1)[-1]
    if target.exists():
        continue
    r = session.get(href, timeout=60)
    if r.status_code != 200:
        print(f"skipped {target.name} ({r.status_code})")
        continue
    target.write_bytes(r.content)
    new += 1
    print(f"saved {target.name}")
    time.sleep(1.5)

print(f"done: {new} new, {len(links) - new} already there or skipped")
