"""Step 3, checks: what must be true of the tables before anybody, person or agent, reads them.

    python -m retail.checks          # prints one line per check, exits 1 if one fails

Each check is one question with a yes or no answer. A check that fails makes this command fail,
and the project's tests with it: a wrong table is worse than a late one, because an agent will
repeat whatever the table holds.
"""

from __future__ import annotations

import sys

import duckdb

from .paths import CUSTOMERS, DATES, LINES_RAW, PRODUCTS, REJECTED, SALES

# (what must be true, a query that returns the number of rows breaking it)
CHECKS: list[tuple[str, str]] = [
    ("no line was lost: raw lines = kept lines + rejected lines",
     "SELECT abs((SELECT count(*) FROM raw) - (SELECT count(*) FROM sales) - (SELECT count(*) FROM rejected))"),
    ("every rejected line has a reason",
     "SELECT count(*) FROM rejected WHERE reason IS NULL OR reason = ''"),
    ("no invoice is counted from both sheets of the source",
     "SELECT count(*) FROM (SELECT invoice FROM sales GROUP BY 1 HAVING count(DISTINCT source_sheet) > 1)"),
    ("one source row gives at most one line",
     "SELECT count(*) FROM (SELECT source_sheet, source_row FROM sales GROUP BY ALL HAVING count(*) > 1)"),
    ("no key column is empty",
     ("SELECT count(*) FROM sales WHERE invoice IS NULL OR invoice_date IS NULL OR stock_code IS NULL "
      "OR quantity IS NULL OR unit_price IS NULL OR country IS NULL OR kind IS NULL")),
    ("every price is above zero",
     "SELECT count(*) FROM sales WHERE unit_price <= 0"),
    ("no quantity is zero",
     "SELECT count(*) FROM sales WHERE quantity = 0"),
    ("amount = quantity x unit price, to the penny",
     "SELECT count(*) FROM sales WHERE abs(amount - quantity * unit_price) > 0.006"),
    ("kind is 'product' or 'charge'",
     "SELECT count(*) FROM sales WHERE kind NOT IN ('product', 'charge')"),
    ("a cancellation is an invoice whose number starts with C, and nothing else",
     "SELECT count(*) FROM sales WHERE is_return <> starts_with(invoice, 'C')"),
    ("product lines of a cancellation have a negative quantity",
     "SELECT count(*) FROM sales WHERE kind = 'product' AND is_return AND quantity > 0"),
    ("product lines of an order have a positive quantity",
     "SELECT count(*) FROM sales WHERE kind = 'product' AND NOT is_return AND quantity < 0"),
    ("an invoice has one customer and one country",
     ("SELECT count(*) FROM (SELECT invoice FROM sales GROUP BY 1 "
      "HAVING count(DISTINCT customer_id) > 1 OR count(DISTINCT country) > 1)")),
    ("a customer number is five digits",
     "SELECT count(*) FROM sales WHERE customer_id IS NOT NULL AND NOT regexp_full_match(customer_id, '[0-9]{5}')"),
    ("the period is 1 December 2009 to 9 December 2011",
     "SELECT CASE WHEN min(invoice_date) = DATE '2009-12-01' AND max(invoice_date) = DATE '2011-12-09' THEN 0 ELSE 1 END FROM sales"),
    ("every one of the 25 months has orders",
     "SELECT abs(25 - count(DISTINCT strftime(invoice_date, '%Y-%m'))) FROM sales WHERE kind = 'product' AND NOT is_return"),
    ("products: one row per stock code",
     "SELECT count(*) FROM (SELECT stock_code FROM products GROUP BY 1 HAVING count(*) > 1)"),
    ("every stock code sold is in products",
     "SELECT count(*) FROM sales s ANTI JOIN products p USING (stock_code)"),
    ("customers: one row per customer number",
     "SELECT count(*) FROM (SELECT customer_id FROM customers GROUP BY 1 HAVING count(*) > 1)"),
    ("every customer number is in customers",
     ("SELECT count(*) FROM (SELECT DISTINCT customer_id FROM sales WHERE customer_id IS NOT NULL) s "
      "ANTI JOIN customers c USING (customer_id)")),
    ("dates: one row per day, no day missing",
     "SELECT abs(count(*) - (datediff('day', min(date), max(date)) + 1)) + (count(*) - count(DISTINCT date)) FROM dates"),
    ("every invoice day is in dates",
     "SELECT count(*) FROM sales s ANTI JOIN dates d ON d.date = s.invoice_date"),
    ("every line set aside for no price really has no price",
     "SELECT count(*) FROM rejected WHERE reason = 'no price' AND unit_price > 0"),
]


def run() -> list[tuple[str, int]]:
    con = duckdb.connect(":memory:")
    for name, path in [("raw", LINES_RAW), ("sales", SALES), ("rejected", REJECTED),
                       ("products", PRODUCTS), ("customers", CUSTOMERS), ("dates", DATES)]:
        con.execute(f"CREATE VIEW {name} AS SELECT * FROM read_parquet('{path}')")
    return [(name, int(con.execute(sql).fetchone()[0])) for name, sql in CHECKS]


if __name__ == "__main__":
    results = run()
    for name, broken in results:
        print(f"{'ok  ' if broken == 0 else 'FAIL'}  {name}" + ("" if broken == 0 else f"  ({broken:,} rows)"))
    failed = sum(1 for _, broken in results if broken)
    print(f"\n{len(results) - failed} of {len(results)} checks pass")
    sys.exit(1 if failed else 0)
