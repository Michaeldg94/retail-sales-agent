"""The tables: every check passes, and the counts are the ones the documents quote."""

import pandas as pd

from retail.checks import run
from retail.paths import LINES_RAW, REJECTED, SALES


def test_every_check_passes():
    broken = [name for name, rows in run() if rows]
    assert not broken, broken


def test_the_counts_the_documents_quote():
    sales, rejected = pd.read_parquet(SALES), pd.read_parquet(REJECTED)
    assert len(sales) + len(rejected) == 1_067_371
    assert rejected["reason"].value_counts().to_dict() == {
        "exported twice": 22_523, "no price": 6_021, "test line": 17, "accounting adjustment": 6}
    assert int(sales["repeats_a_line"].sum()) == 11_802


def test_the_lines_exported_twice_are_identical_copies():
    """Decision 1 of the build keeps one copy of the invoices that both sheets hold. That is only
    right if the two copies are the same, line for line. Proved here from the raw file."""
    raw = pd.read_parquet(LINES_RAW)
    first, second = sorted(raw["source_sheet"].unique())
    in_both = set(raw.loc[raw["source_sheet"] == first, "Invoice"]) & set(raw.loc[raw["source_sheet"] == second, "Invoice"])
    columns = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country"]
    copies = [raw[(raw["source_sheet"] == sheet) & raw["Invoice"].isin(in_both)][columns]
              .fillna("").sort_values(columns).reset_index(drop=True) for sheet in (first, second)]
    assert len(in_both) == 1_088 and len(copies[0]) == len(copies[1]) == 22_523
    assert copies[0].equals(copies[1])
