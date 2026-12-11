"""Where every file of the project lives. One place, so no script builds a path by hand."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# RETAIL_DATA points the whole project at another data folder. The tests use it to rebuild into a
# temporary folder, so that running the tests never rewrites the tables people read.
DATA = Path(os.environ.get("RETAIL_DATA", ROOT / "data"))
RAW = DATA / "raw"
BRONZE = DATA / "bronze"
GOLD = DATA / "gold"
RUNS = ROOT / "runs"
DICTIONARY = ROOT / "data_dictionary.yaml"
SKILL = ROOT / ".claude" / "skills" / "retail-sales-analyst"

ZIP = RAW / "online_retail_ii.zip"
LINES_RAW = BRONZE / "invoice_lines_raw.parquet"
SALES = GOLD / "sales_lines.parquet"
PRODUCTS = GOLD / "products.parquet"
CUSTOMERS = GOLD / "customers.parquet"
DATES = GOLD / "dates.parquet"
REJECTED = GOLD / "rejected_lines.parquet"
BUILD_FILE = GOLD / "_build.json"      # written by pipeline.py: when, counts, every check, the files' fingerprints
TABLES = {"sales_lines": SALES, "products": PRODUCTS, "customers": CUSTOMERS, "dates": DATES}
