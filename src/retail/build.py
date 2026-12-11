"""Step 2, build: from the raw lines to four clean tables a sales team can trust.

    python -m retail.build

The raw file is one long list of invoice lines. This step makes the decisions that turn it into
data, and writes each decision down. Every line that is set aside goes to
`rejected_lines.parquet` with its reason, so nothing disappears in silence.

The five decisions, in the order they are applied:
  1. EXPORTED TWICE. The file has two sheets, and both contain the invoices of 1 to 9 December
     2010. Those lines are kept once (from the second sheet).
  2. TEST LINES. Stock codes TEST001 and TEST002 are the retailer's own tests.
  3. ACCOUNTING ADJUSTMENTS. Invoices whose number starts with A ("Adjust bad debt") are
     bookkeeping, not trade.
  4. NO PRICE. A line with a price of zero is a stock movement, a write-off or a giveaway.
     It moved goods, it did not sell them.
  5. KEPT, AND LABELLED. What remains is trade. Each line gets two labels:
       kind       'product' for a real article, 'charge' for postage, carriage, fees,
                  discounts, vouchers and manual entries
       is_return  true when the invoice number starts with C: the retailer's mark for a
                  cancellation. Its quantities are negative, so its amounts are negative.

One decision NOT taken: 11,802 kept lines repeat another line of the same invoice exactly. It may be
the same article scanned twice, or a mistake: the data cannot tell. They are kept and marked
`repeats_a_line`, and they weigh 0.3 per cent of the value.

The result is a small star: one table of facts (`sales_lines`) and three tables that describe
it (`products`, `customers`, `dates`).
"""

from __future__ import annotations

import pandas as pd

from .paths import CUSTOMERS, DATES, GOLD, LINES_RAW, PRODUCTS, REJECTED, SALES

SECOND_SHEET = "Year 2010-2011"
PRODUCT_CODE = r"^(?:\d{5}[A-Za-z]*|DCGS.*)$"  # five digits and optional letters, or a gift-set code
RAW_COLUMNS = ["Invoice", "StockCode", "Description", "Quantity", "InvoiceDate", "Price", "Customer ID", "Country"]


def typed(raw: pd.DataFrame) -> pd.DataFrame:
    """The raw text columns with real types and plain names."""
    lines = pd.DataFrame({
        "source_sheet": raw["source_sheet"],
        "source_row": raw["source_row"].astype("int64"),
        "invoice": raw["Invoice"].str.strip(),
        "stock_code": raw["StockCode"].str.strip().str.upper(),
        "description": raw["Description"].str.strip(),
        "quantity": pd.to_numeric(raw["Quantity"]).astype("int64"),
        "invoice_ts": pd.to_datetime(raw["InvoiceDate"]),
        "unit_price": pd.to_numeric(raw["Price"]).astype("float64"),
        "customer_id": raw["Customer ID"].str.strip(),
        "country": raw["Country"].str.strip(),
    })
    lines["repeats_a_line"] = raw.duplicated(subset=["source_sheet", *RAW_COLUMNS], keep="first").to_numpy()
    return lines


def reject_reason(lines: pd.DataFrame) -> pd.Series:
    """For every line, the first reason to set it aside, or an empty string to keep it."""
    in_both = set(lines.loc[lines["source_sheet"] != SECOND_SHEET, "invoice"]) & set(
        lines.loc[lines["source_sheet"] == SECOND_SHEET, "invoice"])
    reason = pd.Series("", index=lines.index)
    rules = [
        ("exported twice", lines["invoice"].isin(in_both) & (lines["source_sheet"] != SECOND_SHEET)),
        ("test line", lines["stock_code"].str.startswith("TEST")),
        ("accounting adjustment", lines["invoice"].str.startswith("A")),
        ("no price", lines["unit_price"] <= 0),
    ]
    for name, mask in rules:
        reason = reason.mask((reason == "") & mask, name)
    return reason


def build() -> dict[str, int]:
    lines = typed(pd.read_parquet(LINES_RAW))
    reason = reject_reason(lines)
    GOLD.mkdir(parents=True, exist_ok=True)
    lines[reason != ""].assign(reason=reason[reason != ""]).to_parquet(REJECTED, index=False)

    kept = lines[reason == ""].copy()
    kept["kind"] = kept["stock_code"].str.match(PRODUCT_CODE).map({True: "product", False: "charge"})
    kept["is_return"] = kept["invoice"].str.startswith("C")
    kept["amount"] = (kept["quantity"] * kept["unit_price"]).round(2)
    kept["invoice_date"] = kept["invoice_ts"].dt.date
    sales = kept[[
        "invoice", "invoice_date", "invoice_ts", "stock_code", "quantity", "unit_price", "amount",
        "customer_id", "country", "kind", "is_return", "repeats_a_line", "source_sheet", "source_row",
    ]].sort_values(["invoice_ts", "invoice", "source_row"]).reset_index(drop=True)
    sales.to_parquet(SALES, index=False)

    # products: one row per stock code, named by its most frequent description
    described = kept.dropna(subset=["description"])
    names = (described.groupby(["stock_code", "description"]).size().reset_index(name="n")
             .sort_values(["stock_code", "n", "description"], ascending=[True, False, True])
             .drop_duplicates("stock_code")[["stock_code", "description"]])
    products = (kept.groupby("stock_code").agg(kind=("kind", "first"), first_sold=("invoice_date", "min"),
                                               last_sold=("invoice_date", "max")).reset_index()
                .merge(names, on="stock_code", how="left"))
    products[["stock_code", "description", "kind", "first_sold", "last_sold"]].to_parquet(PRODUCTS, index=False)

    # customers: one row per customer number. A number, never a name: the source holds no names.
    known = kept.dropna(subset=["customer_id"])
    orders = known[~known["is_return"] & (known["kind"] == "product")]
    country = (known.groupby(["customer_id", "country"]).size().reset_index(name="n")
               .sort_values(["customer_id", "n", "country"], ascending=[True, False, True])
               .drop_duplicates("customer_id")[["customer_id", "country"]])
    customers = (orders.groupby("customer_id").agg(first_order=("invoice_date", "min"),
                                                   last_order=("invoice_date", "max"),
                                                   orders=("invoice", "nunique")).reset_index()
                 .merge(country, on="customer_id", how="right"))
    customers["orders"] = customers["orders"].fillna(0).astype("int64")
    customers[["customer_id", "country", "first_order", "last_order", "orders"]].to_parquet(CUSTOMERS, index=False)

    # dates: every day of the period, with the labels people group by
    days = pd.date_range(sales["invoice_date"].min(), sales["invoice_date"].max(), freq="D")
    dates = pd.DataFrame({
        "date": days.date, "year": days.year, "quarter": days.year.astype(str) + "-Q" + days.quarter.astype(str),
        "month": days.strftime("%Y-%m"), "weekday": days.day_name(), "weekday_number": days.day_of_week + 1,
    })
    dates.to_parquet(DATES, index=False)

    return {"raw": len(lines), "kept": len(sales), "rejected": int((reason != "").sum()),
            **{f"rejected: {name}": int(count) for name, count in reason[reason != ""].value_counts().items()},
            "products": len(products), "customers": len(customers), "days": len(dates)}


if __name__ == "__main__":
    for name, count in build().items():
        print(f"{name:<32}{count:>12,}")
