"""Run one query of your own on the project's files, and see the result.

    .venv/bin/python sql.py "SELECT count(*) FROM sales"
    .venv/bin/python sql.py "SELECT source_sheet, count(*) FROM raw GROUP BY 1"

The names you can use (DuckDB SQL):
    raw        the file as served, every value as text (1,067,371 lines; columns "Invoice",
               "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID",
               "Country", and source_sheet, source_row)
    sales      the cleaned sales lines        rejected   the lines set aside, with their reason
    products   one row per stock code         customers  one row per customer number
    dates      one row per day

This is for YOUR checks. It reads the files directly: the server's walls do not apply here.
"""

import sys

import duckdb

from retail.paths import CUSTOMERS, DATES, LINES_RAW, PRODUCTS, REJECTED, SALES

if len(sys.argv) != 2:
    sys.exit(__doc__)
con = duckdb.connect(":memory:")
for name, path in [("raw", LINES_RAW), ("sales", SALES), ("rejected", REJECTED),
                   ("products", PRODUCTS), ("customers", CUSTOMERS), ("dates", DATES)]:
    con.execute(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{path}')")
con.sql(sys.argv[1]).show(max_rows=60, max_width=160)
