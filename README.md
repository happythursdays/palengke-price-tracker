# Palengke Price Tracker

Weekly retail prices of rice, fish, meat, eggs, vegetables, fruits and other basic goods in Metro Manila public markets, collected from the Department of Agriculture's Bantay Presyo reports (2023 to present).

**Live dashboard:** https://palengke-price-tracker.streamlit.app/

![Overview page](screenshots/overview.png)

A Streamlit dashboard on top of the data has three pages:

- **Overview:** this week's prices for six staples against last week and a year ago, the item with the biggest change over the year, this week's biggest movers, which items are cheaper or pricier than usual, and how ten Noche Buena ingredients change from October to December
- **Item explorer:** any of the 127 items against its usual price over 3 months, a year or since 2023, with its recent weeks and where each price came from
- **About the data:** how the 167 reports became one database, and how far to trust the weeks read from scans

Every headline and number on the dashboard is computed from the database, so the page updates itself when a new week is added. Weeks read from scans are drawn as a dashed line everywhere.

![Item explorer page](screenshots/explorer.png)

![About the data page](screenshots/data.png)

## Why

Food prices are in the news every week, but the official numbers are published as one PDF per week. That makes it hard to answer simple questions like "is this a normal price for onions?" or "do prices really go up before Christmas?" This project turns those PDFs into one clean dataset that can answer them.

## Data collection

The DA posts each week's prices as a separate PDF on its [price monitoring page](https://www.da.gov.ph/price-monitoring/). Instead of downloading them by hand, `download.py`:

- reads the price monitoring page and finds every weekly average price report (167 files as of December 2026)
- handles both file naming styles used over the years ("Weekly-Average-Price-..." in 2023, "Weekly-Average-Prices-..." after)
- skips reports already downloaded, so it can be re-run each week to pick up only the newest file
- waits between downloads so it doesn't put load on the DA's server

`inventory.py` then checks every PDF and records whether it contains real text (exported from Excel) or is a scanned image of the page. This matters because text PDFs can be read exactly, while scanned ones need OCR, which can misread numbers (for example, reading 347.13 as 247.13).

Of the 167 reports (August 2023 to December 2026), 70 are text and 97 are scans. The split isn't random: January to August 2024 and April 2026 onward are mostly text, while almost all of 2025 was published as scans. Skipping the scans would leave a year-long hole in the middle of the data, so they have to be read with OCR and checked.

## Reading the text reports

`parse_text.py` reads the 70 text reports into `raw_prices.csv` (6,084 rows: week, category, item, specification, unit, price). The reports look like simple tables, but a few things made them harder to read than expected:

- **Wrapped cells.** Long specifications wrap onto two or three lines, with the price sitting in the middle. Reading line by line attaches the pieces to the wrong items, so the parser uses the table's cell borders and assigns each word to the row it sits inside.
- **Columns move.** Column positions change from report to report, so the split between item name and specification is worked out per page from the spacing between words.
- **Inconsistent formatting.** Headers in different places on multi-page reports, a missing space in a date ("October13-18"), stray characters before a category name, and Excel errors (`#DIV/0!`) left in two cells.

Every price line in every report is accounted for. That's checked by comparing the parsed row count against a plain count of price lines in each PDF. Prices marked with `*` (sold only in some markets) and Excel errors are kept, with a flag. One price in the December 8-13, 2025 report has no item name in the original and is left out instead of guessed.

The DA's own category headers aren't reliable (one report lists pork, chicken and eggs under "BEEF PRODUCTS"), so categories are assigned per item during cleaning.

## Cleaning: one name per item

Over three years the DA used 241 different names for 127 products. "Bangus" became "Bangus, Large" and then "Milkfish (Bangus)"; "Pork Ham, Kasim" became "Pork Picnic Shoulder (Kasim), Local". Two files handle this:

- `items.csv` lists the 127 products, each with a clean name, a category and a unit, plus a note when something about it changed and, if the DA changed what the item covers, the date it changed (`changed_on`)
- `name_map.csv` lists every name the DA has used and which product it means

Names were merged only when they're clearly the same product renamed. When the definition itself changed, the products are kept apart. For example, rice moved from "Yellow Tag / White Tag" grades to "5% broken / 1-19% bran streak" grades in November 2024, and Japanese corn was replaced by sweet corn in July 2024.

When the definition changes but the name stays, like local broccoli once imported broccoli got its own row in November 2026, `changed_on` marks the date. "Usual price" comparisons only use weeks from that date on, so old prices for a different product don't make the new one look cheap.

Every merge was checked by comparing the last price under the old name with the first price under the new one. Where the two names appear in neighboring weeks, rice, meat, fish and eggs stay within about 2%. The larger changes all fall across the five-week gap over Christmas 2025, when vegetable prices come down from their holiday peak.

A few labeling slips in the source are handled explicitly. In the November 2026 reports, imported rice appears under a "RICE-FOR-ALL" heading; it's treated as imported, since the varieties and prices continue the imported series exactly.

## Database

`build_db.py` loads everything into `palengke.db`, a SQLite database:

| Table | What's in it |
|---|---|
| `items` | the 127 products, with category, unit, notes and the date a definition changed |
| `name_map` | every DA name and the product it maps to |
| `reports` | one row per weekly report: text or scan, week covered, rows read |
| `prices` | one price per product per week, with the original value, its source (`text` or `ocr`) and any flag |

If a future report uses a name that isn't in `name_map.csv`, the script lists it instead of guessing, so it can be added by hand.

## Run it

```
python -m pip install -r requirements.txt
python download.py
python inventory.py
python parse_text.py
python ocr_scans.py    (optional; its output, ocr_prices.csv, is already in the repo)
python build_db.py
```

To open the dashboard:

```
python -m streamlit run app.py
```

The dashboard code is in `app.py` (header and page switching), `views.py` (the three pages), `queries.py` (reads the database) and `charts.py` (the price charts), styled by `styles.css` and `.streamlit/config.toml`.

PDFs are saved to `pdfs/weekly/` (not committed to this repo, since they can be downloaded again). The inventory is saved to `inventory.csv`, the parsed prices to `raw_prices.csv`, and the database to `palengke.db`.

## Reading the scanned reports

97 of the 167 reports, including almost all of September 2024 to March 2026, were published as scanned images. Skipping them would leave a year-and-a-half hole, so `ocr_scans.py` reads them with OCR into `ocr_prices.csv`. It's a one-time job: reports have been published as text since April 2026.

The scans are low resolution (81 to 245 dpi; in the worst ones a digit is about 7 pixels tall), so the pipeline is built to catch its own mistakes rather than trust the OCR:

- **Engine.** Tesseract got only about half of the prices right on a test set. RapidOCR, a deep-learning recognizer (PaddleOCR models), read every digit of the same set correctly, so that's what's used.
- **Table grid.** Row and column borders are detected in each image, and every piece of text is placed in its row and column by position.
- **Names by row order.** OCR garbles names ("Crieken Eaa Write.Peweel"), so each scan is aligned against the nearest text report in time, the way a diff tool aligns two files. A row can only match the item at its position, which fixes mixups like egg sizes and gives each row the exact DA name and rice category.
- **Prices by format only.** A missing decimal point is restored, since every price has two decimals, and common letter-for-digit swaps (T for 7, S for 5) are undone. Nothing else is changed.
- **Plausibility.** A price under 0.45 or over 2.2 times the same item's price in the matched text week is re-read from an enlarged crop of that one cell. If it's still implausible, it's set aside.
- **One-week spikes.** `build_db.py` sets aside OCR prices that jump away from both neighboring weeks while those neighbors agree. Spikes like that happen to 0.53% of OCR prices but only 0.06% of exact text prices, so they're almost all misreads.

Set-aside values keep their raw reading and a flag in the database, but have no price, so they never reach a chart. Of 7,624 OCR rows, 6,838 have a usable price.

**Accuracy.** A manual check of 19 values on the lowest-resolution scan (October 2023) found one misread that got through: 439.18 read as 499.18. The checks catch large misreads, but small single-digit swaps can still slip through, roughly 1 in 20 on the worst scans. Every price is tagged with its source (`text` or `ocr`) so the difference is always visible.

The OCR step needs `pdfimages` (from Poppler) and the packages in `requirements-ocr.txt`. Since it only has to run once, `ocr_prices.csv` is committed to the repo.

## Data source

Department of Agriculture, Agribusiness and Marketing Assistance Service (DA-AMAS), Bantay Presyo Monitoring: weekly average retail prices of selected agri-fishery commodities in NCR markets. This project is not affiliated with the DA.
