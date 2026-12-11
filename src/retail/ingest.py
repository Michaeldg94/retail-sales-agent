"""Step 1, ingest: fetch the public file and store it exactly as served.

    python -m retail.ingest

Source: "Online Retail II", UCI Machine Learning Repository, licence CC BY 4.0
(https://archive.ics.uci.edu/dataset/502/online+retail+ii). Every invoice line of a UK online
retailer of gifts, from 1 December 2009 to 9 December 2011, in one Excel file with two sheets.

Two rules of this step:
  * Nothing is cleaned here. Every value is kept as text, as the file gives it, with the sheet
    and the row number it came from. Cleaning is a decision, and decisions belong to build.py.
  * A file already on disk is never fetched again, so a stopped run restarts where it was.
"""

from __future__ import annotations

import sys
import urllib.request
import zipfile

import pandas as pd

from .paths import BRONZE, LINES_RAW, RAW, ZIP

URL = "https://archive.ics.uci.edu/static/public/502/online+retail+ii.zip"
AGENT = "Mozilla/5.0 (X11; Linux x86_64) retail-sales-agent"
COLUMNS = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country"]


def download() -> None:
    """Fetch the zip once."""
    if ZIP.exists():
        print(f"already on disk: {ZIP.name}")
        return
    RAW.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(URL, headers={"User-Agent": AGENT})
    with urllib.request.urlopen(request, timeout=300) as response:
        ZIP.write_bytes(response.read())
    print(f"downloaded: {ZIP.name} ({ZIP.stat().st_size / 1e6:.1f} MB)")


def to_bronze() -> None:
    """Both sheets of the Excel file into one Parquet file, every value as text."""
    if LINES_RAW.exists():
        print(f"already on disk: {LINES_RAW.name}")
        return
    BRONZE.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(ZIP) as archive:
        name = next(n for n in archive.namelist() if n.lower().endswith(".xlsx"))
        with archive.open(name) as handle:
            sheets = pd.read_excel(handle, sheet_name=None, dtype=str, engine="openpyxl")
    frames = []
    for sheet, frame in sheets.items():
        missing = [column for column in COLUMNS if column not in frame.columns]
        if missing:
            sys.exit(f"sheet {sheet!r} has no column {missing}: the source changed, stop here")
        frame = frame[COLUMNS].copy()
        frame.insert(0, "source_row", range(2, len(frame) + 2))  # row 1 of a sheet is the header
        frame.insert(0, "source_sheet", sheet)
        frames.append(frame)
    lines = pd.concat(frames, ignore_index=True)
    lines.to_parquet(LINES_RAW, index=False)
    print(f"bronze: {len(lines):,} lines from {len(sheets)} sheets -> {LINES_RAW.name}")


if __name__ == "__main__":
    download()
    to_bronze()
