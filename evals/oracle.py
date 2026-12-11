"""The known answers, counted apart.

    python evals/oracle.py          # writes evals/expected.json

The agents read the cleaned tables through the server, which computes in DuckDB SQL. This file
starts again from the RAW lines and computes every expected answer in pandas, with its own
code for the cleaning rules. If both agree, a mistake would have to be made twice in the same
way. A number is never checked against the code that produced it.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "bronze" / "invoice_lines_raw.parquet"
TARGET = Path(__file__).with_name("expected.json")


def clean_product_lines() -> pd.DataFrame:
    """Product lines of trade, from the raw file, by the rules written in build.py's header."""
    raw = pd.read_parquet(RAW)
    d = pd.DataFrame({
        "sheet": raw["source_sheet"], "invoice": raw["Invoice"].str.strip(),
        "code": raw["StockCode"].str.strip().str.upper(), "name": raw["Description"].str.strip(),
        "qty": raw["Quantity"].astype(int), "price": raw["Price"].astype(float),
        "when": pd.to_datetime(raw["InvoiceDate"]), "customer": raw["Customer ID"], "country": raw["Country"].str.strip(),
    })
    first, second = sorted(d["sheet"].unique())
    twice = set(d.loc[d["sheet"] == first, "invoice"]) & set(d.loc[d["sheet"] == second, "invoice"])
    d = d[~((d["sheet"] == first) & d["invoice"].isin(twice))]
    d = d[~d["code"].str.startswith("TEST") & ~d["invoice"].str.startswith("A") & (d["price"] > 0)]
    d = d[d["code"].str.fullmatch(r"\d{5}[A-Z]*") | d["code"].str.startswith("DCGS")].copy()
    d["amount"] = (d["qty"] * d["price"]).round(2)
    d["back"] = d["invoice"].str.startswith("C")
    d["day"] = d["when"].dt.normalize()
    return d


def window(d: pd.DataFrame, start: str, end: str) -> pd.DataFrame:
    return d[(d["day"] >= start) & (d["day"] <= end)]


def figures(d: pd.DataFrame) -> dict:
    sold, back = d[~d["back"]], d[d["back"]]
    gross, returns = sold["amount"].sum(), -back["amount"].sum()
    return {"gross": round(gross, 2), "returns": round(returns, 2), "net": round(gross - returns, 2),
            "orders": int(sold["invoice"].nunique()), "return_rate_pct": round(100 * returns / gross, 2)}


def main() -> None:
    d = clean_product_lines()
    names = d.dropna(subset=["name"]).groupby("code")["name"].agg(lambda s: s.value_counts().index[0])
    y2010, y2011 = window(d, "2010-01-01", "2010-12-31"), window(d, "2011-01-01", "2011-12-09")
    expected: dict = {}
    expected["y2011"] = figures(y2011)
    # How much of the year's returns comes from its two largest cancelled invoices. Each one
    # cancels an order entered a few minutes before, so half of the "returns" are two corrections.
    back_each = -y2011[y2011["back"]].groupby("invoice")["amount"].sum()
    expected["y2011"]["two_largest_cancellations_share_pct"] = round(100 * back_each.nlargest(2).sum() / back_each.sum(), 1)
    expected["y2010"] = figures(y2010)
    expected["nov_2011"] = figures(window(d, "2011-11-01", "2011-11-30"))
    expected["dec_2011"] = figures(window(d, "2011-12-01", "2011-12-09"))

    by_month = d.groupby(d["day"].dt.strftime("%Y-%m"))["amount"].sum()
    expected["best_month"] = {"month": by_month.idxmax(), "net": round(by_month.max(), 2)}

    net_2011 = y2011.groupby("code")["amount"].sum()
    expected["top_product_2011"] = {"code": net_2011.idxmax(), "name": names[net_2011.idxmax()], "net": round(net_2011.max(), 2)}
    units_2010 = y2010[~y2010["back"]].groupby("code")["qty"].sum()
    expected["top_units_2010"] = {"code": units_2010.idxmax(), "name": names[units_2010.idxmax()], "units": int(units_2010.max())}
    back_2011 = -y2011[y2011["back"]].groupby("code")["amount"].sum()
    expected["most_returned_2011"] = {"code": back_2011.idxmax(), "name": names[back_2011.idxmax()], "returns": round(back_2011.max(), 2)}

    countries = y2011.groupby("country")["amount"].sum().sort_values(ascending=False)
    expected["second_country_2011"] = {"name": countries.index[1], "net": round(countries.iloc[1], 2),
                                       "share_pct": round(100 * countries.iloc[1] / countries.sum(), 2)}

    known = y2011[~y2011["back"] & y2011["customer"].notna()]
    orders_each = known.groupby("customer")["invoice"].nunique()
    first_order = d[~d["back"] & d["customer"].notna()].groupby("customer")["day"].min()
    expected["customers_2011"] = {
        "identified": int(orders_each.size), "repeat": int((orders_each >= 2).sum()),
        "repeat_share_pct": round(100 * (orders_each >= 2).mean(), 2),
        "new": int(((first_order >= "2011-01-01") & (first_order <= "2011-12-09")).sum()),
    }
    # How concentrated the sales are: the share of the identified customers' net sales that the
    # top tenth of them make. Net sales count the returns. A customer counts if he ordered in 2011.
    net_each = y2011[y2011["customer"].isin(orders_each.index)].groupby("customer")["amount"].sum().sort_values(ascending=False)
    top = net_each.head(math.ceil(len(net_each) * 0.1))
    expected["customers_2011"]["top_tenth_share_pct"] = round(100 * top.sum() / net_each.sum(), 1)

    q3_2010 = figures(window(d, "2010-07-01", "2010-09-30"))["net"]
    q3_2011 = figures(window(d, "2011-07-01", "2011-09-30"))["net"]
    expected["q3"] = {"y2010": q3_2010, "y2011": q3_2011, "change_pct": round(100 * (q3_2011 - q3_2010) / q3_2010, 2)}

    weekdays = y2010.groupby(y2010["day"].dt.day_name())["amount"].sum()
    expected["best_weekday_2010"] = {"name": weekdays.idxmax(), "net": round(weekdays.max(), 2)}

    bag = y2011[(y2011["code"] == "85099B") & ~y2011["back"]]
    expected["jumbo_bag_2011"] = {"code": "85099B", "name": names["85099B"], "units": int(bag["qty"].sum())}

    orders_2011 = y2011[~y2011["back"]]
    expected["lines_per_order_2011"] = {"mean": round(orders_2011.groupby("invoice").size().mean(), 1)}

    TARGET.write_text(json.dumps(expected, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    print(json.dumps(expected, indent=2, ensure_ascii=False, default=str))


if __name__ == "__main__":
    main()
