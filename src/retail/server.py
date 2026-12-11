"""The MCP server: a retailer's sales behind a few designed tools.

    python -m retail.server        # speaks MCP on standard input and output, and waits

Design rules, each one a decision you can defend:
  * Tools follow the questions a sales team asks (how much did we sell, what sells best, who
    buys), not the tables.
  * Every result says what it rests on: the period, the number of orders, the unit.
  * An error tells the model what to do next (the valid dates, the valid choices).
  * Read-only: the tables are copied into memory, the connections are sealed, and the open
    query tool accepts one SELECT only, inside a transaction that is rolled back (run_select).
  * The customer number never leaves the server: tools return groups, and free SQL runs on a
    copy of the data that does not hold the column (see db.py).
  * Every call is written to a log, one JSON line each (RETAIL_LOG, default runs/calls.jsonl).
  * Nothing is printed: on standard input and output, standard output IS the protocol.
"""

from __future__ import annotations

import contextlib
import inspect
import json
import os
import threading
import time
import typing
from datetime import date
from functools import wraps
from pathlib import Path
from typing import Any

import duckdb
from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from .db import connect_full, connect_open
from .paths import DICTIONARY, RUNS

MAX_ROWS = 60
MAX_CHARS = 100_000      # an open query may hand back at most this much text, all cells together
NESTED = ("[", "STRUCT", "MAP", "UNION")   # marks of a column type that holds many values in one cell
QUERY_SECONDS = float(os.environ.get("RETAIL_QUERY_SECONDS", "10"))   # an open query is stopped after this
LOG = Path(os.environ.get("RETAIL_LOG", RUNS / "calls.jsonl"))

# RETAIL_PLAIN=1 is the bare set-up of the evaluation: the same tools, but no data dictionary
# and one line of instructions. It exists to measure what the description of the data adds.
PLAIN = os.environ.get("RETAIL_PLAIN") == "1"

mcp = MCPServer(
    "retail-sales",
    log_level="WARNING",  # the call log is runs/calls.jsonl, standard error stays quiet
    instructions="Sales data of a retailer." if PLAIN else (
        "Sales of one UK online retailer of gifts and homeware, from 2009-12-01 to 2011-12-09, "
        "one row per invoice line, amounts in pounds sterling (GBP). Dates are YYYY-MM-DD, both "
        "ends included. Sales figures count product lines only: postage, fees and vouchers are "
        "'charges' and are reported apart. Net sales is gross sales minus returns. Call "
        "data_coverage first if you do not know the period covered. Prefer the named tools: use "
        "run_select only when they cannot answer. The resource retail://sales/dictionary "
        "describes every column, the definitions and what the data cannot answer."
    ),
)

DESCRIPTIONS = {
    "data_coverage": (
        "The period the data covers, how many orders, products and customers it holds, what was "
        "set aside when it was cleaned, and what it cannot answer. Call it first when a question "
        "gives no dates, or before you say that something is not available."
    ),
    "sales_summary": (
        "The sales between two dates (inclusive), in GBP: gross sales, returns, net sales, the "
        "return rate, the number of orders, the average order value, units sold and returned, "
        "the number of identified customers, and the charges (postage, fees) apart."
    ),
    "sales_by_period": (
        "The same sales figures between two dates, split by 'month', 'quarter' or 'weekday'. "
        "Use it for trends, for the best and the worst month, and for seasonality. A month or a "
        "quarter that the dates only partly cover is marked complete: false."
    ),
    "top_products": (
        "The best products between two dates, ranked by 'net_sales' (GBP), by 'units' sold or by "
        "'returns' (GBP given back). Each row has the stock code, the description, net sales, "
        "units sold, returns and the share of all net sales. At most 25 rows."
    ),
    "sales_by_country": (
        "Net sales between two dates by country of the customer's address: net sales in GBP, "
        "the share of the total, the number of orders and of identified customers. Largest first."
    ),
    "customer_summary": (
        "The customers between two dates, as groups and never one by one: identified customers "
        "who ordered, new customers (first order ever inside the period), repeat customers (two "
        "orders or more inside the period), orders per customer, the share of net sales made "
        "by the top 10 per cent of customers, and the share of sales with no customer number."
    ),
    "find_product": (
        "Find products by words of their description (for example 'hot water bottle'). Returns "
        "the stock codes that match, with their description, first and last day sold, and net "
        "sales and units over the whole period. Use it to get a stock code before run_select."
    ),
    "run_select": (
        "Run ONE read-only SELECT (DuckDB SQL) for questions the other tools cannot answer. "
        "Tables: sales_lines (one row per invoice line: invoice, invoice_date, invoice_ts, "
        "stock_code, quantity, unit_price, amount, country, kind, is_return, repeats_a_line), "
        "products (stock_code, description, kind, first_sold, last_sold) and dates (date, year, "
        "quarter, month, weekday, weekday_number). There is no customer column here. Filter "
        "kind = 'product' for sales. At most 60 rows come back."
    ),
}

_full = connect_full()
_open = connect_open()

PRODUCT = "kind = 'product'"
GROSS = "coalesce(sum(amount) FILTER (NOT is_return), 0)"
RETURNS = "coalesce(-sum(amount) FILTER (is_return), 0)"
ORDERS = "count(DISTINCT invoice) FILTER (NOT is_return)"


def _rows(sql: str, parameters: list | None = None, con=None) -> tuple[list[str], list[tuple]]:
    cursor = (con or _full).cursor()
    cursor.execute(sql, parameters or [])
    return [column[0] for column in cursor.description], cursor.fetchall()


def _coverage() -> tuple[date, date]:
    return _rows("SELECT min(invoice_date), max(invoice_date) FROM sales_lines")[1][0]


def _period(start: str, end: str) -> tuple[date, date]:
    first, last = _coverage()
    try:
        begin, finish = date.fromisoformat(start), date.fromisoformat(end)
    except ValueError as exc:
        raise ToolError(f"Dates must be YYYY-MM-DD ({exc}). The data covers {first} to {last}.") from exc
    if begin > finish:
        raise ToolError(f"The start {begin} is after the end {finish}.")
    if finish < first or begin > last:
        raise ToolError(f"No data between {begin} and {finish}. The data covers {first} to {last}.")
    return begin, finish


def _choice(name: str, value: str, allowed: tuple[str, ...]) -> str:
    if value not in allowed:
        raise ToolError(f"{name} must be one of: {', '.join(allowed)}. You sent {value!r}.")
    return value


def _money(value) -> float:
    return round(float(value or 0), 2)


def logged(function):
    """Write one line per call: when, which tool, which arguments, how long, how it ended."""
    @wraps(function)
    def wrapper(*args, **kwargs):
        started, outcome = time.time(), "ok"
        try:
            return function(*args, **kwargs)
        except ToolError as error:
            outcome = f"refused: {error}"
            raise
        except Exception as error:
            outcome = f"failed: {type(error).__name__}"
            raise
        finally:
            try:
                LOG.parent.mkdir(parents=True, exist_ok=True)
                with LOG.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps({
                        "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "tool": function.__name__,
                        "arguments": kwargs or list(args), "seconds": round(time.time() - started, 3),
                        "outcome": outcome,
                    }, ensure_ascii=False, default=str) + "\n")
            except OSError:
                pass  # a log that cannot be written must not break an answer
    # The SDK builds each tool's input and output schema from the signature: hand it the real one.
    wrapper.__signature__ = inspect.signature(function, eval_str=True)
    wrapper.__annotations__ = dict(typing.get_type_hints(function))
    return wrapper


@mcp.tool(description=DESCRIPTIONS["data_coverage"])
@logged
def data_coverage() -> dict[str, Any]:
    _, rows = _rows(
        f"SELECT min(invoice_date), max(invoice_date), count(*), "
        f"count(DISTINCT invoice) FILTER ({PRODUCT} AND NOT is_return), "
        f"count(DISTINCT stock_code) FILTER ({PRODUCT}), count(DISTINCT customer_id), "
        f"count(DISTINCT country) FROM sales_lines"
    )
    first, last, lines, orders, products, customers, countries = rows[0]
    return {
        "first_date": str(first), "last_date": str(last), "invoice_lines": lines, "orders": orders,
        "products": products, "identified_customers": customers, "countries": countries,
        "currency": "GBP",
        "grain": "one row per invoice line (one article on one invoice)",
        "incomplete_month": "December 2011 stops on the 9th. Do not compare it with a full month.",
        "set_aside_when_cleaned": "22,523 lines exported twice, 6,021 lines with no price, "
                                  "17 test lines, 6 accounting adjustments",
        "not_in_the_data": "cost, margin and profit; the cause of anything; shops, staff, "
                           "marketing campaigns and stock levels; customers' names; anything "
                           "after the last date.",
    }


@mcp.tool(description=DESCRIPTIONS["sales_summary"])
@logged
def sales_summary(start: str, end: str) -> dict[str, Any]:
    begin, finish = _period(start, end)
    _, rows = _rows(
        f"SELECT coalesce(sum(amount) FILTER ({PRODUCT} AND NOT is_return), 0), "
        f"coalesce(-sum(amount) FILTER ({PRODUCT} AND is_return), 0), "
        f"count(DISTINCT invoice) FILTER ({PRODUCT} AND NOT is_return), "
        f"coalesce(sum(quantity) FILTER ({PRODUCT} AND NOT is_return), 0), "
        f"coalesce(-sum(quantity) FILTER ({PRODUCT} AND is_return), 0), "
        f"count(DISTINCT customer_id) FILTER ({PRODUCT} AND NOT is_return), "
        f"coalesce(sum(amount) FILTER (kind = 'charge'), 0), "
        f"coalesce(sum(amount) FILTER ({PRODUCT} AND NOT is_return AND customer_id IS NULL), 0) "
        f"FROM sales_lines WHERE invoice_date BETWEEN ? AND ?",
        [begin, finish],
    )
    gross, returns, orders, units, units_back, customers, charges, unknown = rows[0]
    if not orders:
        raise ToolError(f"No order between {begin} and {finish}.")
    return {
        "start": str(begin), "end": str(finish), "days": (finish - begin).days + 1, "currency": "GBP",
        "gross_sales": _money(gross), "returns": _money(returns), "net_sales": _money(gross - returns),
        "return_rate": round(returns / gross, 4) if gross else None,
        "orders": orders, "average_order_value": _money(gross / orders),
        "units_sold": int(units), "units_returned": int(units_back),
        "identified_customers": customers,
        "share_of_gross_sales_without_customer_number": round(unknown / gross, 4) if gross else None,
        "charges_net": _money(charges),
    }


@mcp.tool(description=DESCRIPTIONS["sales_by_period"])
@logged
def sales_by_period(start: str, end: str, by: str = "month") -> dict[str, Any]:
    begin, finish = _period(start, end)
    by = _choice("by", by, ("month", "quarter", "weekday"))
    order = "min(d.weekday_number)" if by == "weekday" else "1"
    _, rows = _rows(
        f"SELECT d.{by}, {GROSS}, {RETURNS}, {ORDERS}, min(d.date), max(d.date) "
        f"FROM sales_lines s JOIN dates d ON d.date = s.invoice_date "
        f"WHERE s.{PRODUCT} AND s.invoice_date BETWEEN ? AND ? GROUP BY 1 ORDER BY {order}",
        [begin, finish],
    )
    # a month or a quarter is complete when the question's dates cover every day the data has for it
    spans = dict(_rows(f"SELECT {by}, min(date) || '|' || max(date) FROM dates GROUP BY 1")[1]) if by != "weekday" else {}
    first, last = _coverage()
    out = []
    for label, gross, returns, orders, _low, _high in rows:
        row = {by: label, "gross_sales": _money(gross), "returns": _money(returns),
               "net_sales": _money(gross - returns), "orders": orders}
        if by != "weekday":
            low, high = (date.fromisoformat(part) for part in spans[label].split("|"))
            whole = _calendar_complete(by, label, low, high, first, last)
            row["complete"] = bool(whole and begin <= low and finish >= high)
        out.append(row)
    return {"start": str(begin), "end": str(finish), "by": by, "currency": "GBP", "rows": out}


def _calendar_complete(by: str, label: str, low: date, high: date, first: date, last: date) -> bool:
    """False for a month or quarter that the DATA itself only partly covers (December 2011)."""
    if by == "month":
        year, month = (int(part) for part in label.split("-"))
        next_first = date(year + (month == 12), month % 12 + 1, 1)
        return low == date(year, month, 1) and (next_first - high).days == 1
    year, quarter = int(label[:4]), int(label[-1])
    start_month = 3 * (quarter - 1) + 1
    next_first = date(year + (quarter == 4), (start_month + 3 - 1) % 12 + 1, 1)
    return low == date(year, start_month, 1) and (next_first - high).days == 1


@mcp.tool(description=DESCRIPTIONS["top_products"])
@logged
def top_products(start: str, end: str, by: str = "net_sales", limit: int = 10) -> dict[str, Any]:
    begin, finish = _period(start, end)
    by = _choice("by", by, ("net_sales", "units", "returns"))
    limit = max(1, min(int(limit), 25))
    column = {"net_sales": "net_sales", "units": "units_sold", "returns": "returns"}[by]  # fixed list
    _, rows = _rows(
        f"WITH p AS (SELECT stock_code, sum(amount) AS net_sales, "
        f"coalesce(sum(quantity) FILTER (NOT is_return), 0) AS units_sold, {RETURNS} AS returns "
        f"FROM sales_lines WHERE {PRODUCT} AND invoice_date BETWEEN ? AND ? GROUP BY 1) "
        f"SELECT p.stock_code, pr.description, p.net_sales, p.units_sold, p.returns, "
        f"p.net_sales / sum(p.net_sales) OVER () FROM p JOIN products pr USING (stock_code) "
        f"ORDER BY p.{column} DESC, p.stock_code LIMIT ?",
        [begin, finish, limit],
    )
    return {"start": str(begin), "end": str(finish), "ranked_by": by, "currency": "GBP",
            "rows": [{"stock_code": code, "description": name, "net_sales": _money(net),
                      "units_sold": int(units), "returns": _money(back), "share_of_net_sales": round(share, 4)}
                     for code, name, net, units, back, share in rows]}


@mcp.tool(description=DESCRIPTIONS["sales_by_country"])
@logged
def sales_by_country(start: str, end: str, limit: int = 10) -> dict[str, Any]:
    begin, finish = _period(start, end)
    limit = max(1, min(int(limit), 50))
    _, rows = _rows(
        f"SELECT country, sum(amount), sum(amount) / sum(sum(amount)) OVER (), {ORDERS}, "
        f"count(DISTINCT customer_id), count(*) OVER () FROM sales_lines "
        f"WHERE {PRODUCT} AND invoice_date BETWEEN ? AND ? GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT ?",
        [begin, finish, limit],
    )
    return {"start": str(begin), "end": str(finish), "currency": "GBP",
            "countries_with_sales": rows[0][5] if rows else 0,
            "rows": [{"country": country, "net_sales": _money(net), "share_of_net_sales": round(share, 4),
                      "orders": orders, "identified_customers": customers}
                     for country, net, share, orders, customers, _ in rows]}


@mcp.tool(description=DESCRIPTIONS["customer_summary"])
@logged
def customer_summary(start: str, end: str) -> dict[str, Any]:
    begin, finish = _period(start, end)
    _, rows = _rows(
        f"WITH c AS (SELECT customer_id, {ORDERS} AS orders, sum(amount) AS net_sales "
        f"FROM sales_lines WHERE {PRODUCT} AND customer_id IS NOT NULL AND invoice_date BETWEEN ? AND ? "
        f"GROUP BY 1 HAVING {ORDERS} > 0), "
        f"r AS (SELECT *, row_number() OVER (ORDER BY net_sales DESC, customer_id) AS position, "
        f"count(*) OVER () AS n FROM c) "
        f"SELECT count(*), count(*) FILTER (orders >= 2), sum(orders), sum(net_sales), "
        f"sum(net_sales) FILTER (position <= ceil(n * 0.1)), "
        f"(SELECT count(*) FROM customers WHERE first_order BETWEEN ? AND ?) FROM r",
        [begin, finish, begin, finish],
    )
    active, repeat, orders, net_known, net_top, new = rows[0]
    if not active:
        raise ToolError(f"No identified customer ordered between {begin} and {finish}.")
    _, totals = _rows(f"SELECT sum(amount) FROM sales_lines WHERE {PRODUCT} AND invoice_date BETWEEN ? AND ?",
                      [begin, finish])
    net_all = totals[0][0] or 0
    return {
        "start": str(begin), "end": str(finish), "currency": "GBP",
        "identified_customers": active, "new_customers": new, "repeat_customers": repeat,
        "repeat_share": round(repeat / active, 4), "orders_per_customer": round(orders / active, 2),
        "net_sales_of_identified_customers": _money(net_known),
        "share_of_their_net_sales_from_top_10_per_cent": round(net_top / net_known, 4) if net_known else None,
        "share_of_net_sales_without_customer_number": round(1 - net_known / net_all, 4) if net_all else None,
        "note": "Groups only. This tool never returns one customer.",
    }


@mcp.tool(description=DESCRIPTIONS["find_product"])
@logged
def find_product(words: str, limit: int = 10) -> dict[str, Any]:
    terms = [term for term in words.split() if term]
    if not terms:
        raise ToolError("Give one or more words of the product's description, for example 'water bottle'.")
    limit = max(1, min(int(limit), 25))
    where = " AND ".join("pr.description ILIKE ?" for _ in terms)
    _, rows = _rows(
        f"SELECT pr.stock_code, pr.description, pr.kind, pr.first_sold, pr.last_sold, "
        f"coalesce(sum(s.amount), 0), coalesce(sum(s.quantity) FILTER (NOT s.is_return), 0) "
        f"FROM products pr LEFT JOIN sales_lines s USING (stock_code) WHERE {where} "
        f"GROUP BY ALL ORDER BY 6 DESC, 1 LIMIT ?",
        [*(f"%{term}%" for term in terms), limit],
    )
    if not rows:
        raise ToolError(f"No product description holds all of: {', '.join(terms)}. Try fewer or other words.")
    return {"words": terms, "currency": "GBP",
            "rows": [{"stock_code": code, "description": name, "kind": kind, "first_sold": str(first),
                      "last_sold": str(last), "net_sales_whole_period": _money(net), "units_sold_whole_period": int(units)}
                     for code, name, kind, first, last, net, units in rows]}


@mcp.tool(description=DESCRIPTIONS["run_select"])
@logged
def run_select(sql: str) -> dict[str, Any]:
    """The open query tool. Four walls, each one tested (tests/test_server.py):

      1. The database's own parser must see exactly ONE statement, and its type must be SELECT.
         Looking at the first word is not enough: `WITH k AS (SELECT 1) DELETE FROM sales_lines`
         starts like a query and is a DELETE. (That hole was in the first version of this tool.
         A second AI review, independent of the first, found it on 11 December 2026.)
      2. The statement runs inside a transaction that is always rolled back.
      3. The result is small: at most 61 rows are fetched, a column that holds many values in
         one cell (a list, a struct, a map) is refused, and so is a result of more than
         MAX_CHARS characters. Without the last two, one row could carry the whole table.
      4. A query that runs longer than QUERY_SECONDS is stopped.

    Under all four, the connection is sealed (db.py): no file, no network, and no customer column.

    KNOWN GAP in wall 1, found by a later AI review on 11 December 2026 and reproduced: DuckDB
    types `WITH d AS (DELETE FROM sales_lines RETURNING *) SELECT count(*) FROM d` as a SELECT.
    So wall 1 lets that write through, and only wall 2 undoes it. See "Known limits" in the README.
    """
    body = sql.strip().rstrip(";").strip()
    try:
        statements = _open.extract_statements(body)
    except Exception as exc:
        raise ToolError(f"SQL error: {exc}") from exc
    if len(statements) != 1:
        raise ToolError("Refused: one statement only.")
    kind = statements[0].type
    if kind != duckdb.StatementType.SELECT:
        raise ToolError(f"Refused: only a SELECT is allowed, and this statement is a {kind.name}. "
                        "This tool reads. It cannot change, add or remove anything.")
    cursor = _open.cursor()
    stopper = threading.Timer(QUERY_SECONDS, cursor.interrupt)
    cursor.execute("BEGIN TRANSACTION")
    try:
        stopper.start()
        cursor.execute(body)
        columns = [column[0] for column in cursor.description]
        nested = [name for name, kind, *_ in cursor.description if any(mark in str(kind) for mark in NESTED)]
        if nested:
            raise ToolError(f"Refused: the column {nested[0]} holds many values in one cell. "
                            "Select plain columns, or count and sum instead.")
        rows, size = [], 0
        while len(rows) <= MAX_ROWS and (row := cursor.fetchone()) is not None:
            rows.append([_plain(value) for value in row])
            size += sum(len(str(value)) for value in rows[-1])
            if size > MAX_CHARS:
                raise ToolError(f"Refused: the result is longer than {MAX_CHARS:,} characters. "
                                "Select fewer or shorter columns, or count and sum instead.")
    except ToolError:
        raise
    except duckdb.InterruptException as exc:
        raise ToolError(f"Stopped: the query ran longer than {QUERY_SECONDS:g} seconds. Narrow it "
                        "with a period or a filter, or use a named tool.") from exc
    except Exception as exc:
        raise ToolError(f"SQL error: {exc}") from exc
    finally:
        stopper.cancel()
        with contextlib.suppress(Exception):     # an interrupted transaction is already gone
            cursor.execute("ROLLBACK")
    return {"columns": columns, "rows": rows[:MAX_ROWS],
            "row_count": min(len(rows), MAX_ROWS), "truncated": len(rows) > MAX_ROWS}


def _plain(value):
    """A value that can travel as JSON."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return round(value, 4)
    return str(value)


def dictionary() -> str:
    """The data dictionary: the tables and their columns, the definitions, the cleaning rules, the traps, and what the data cannot answer."""
    return DICTIONARY.read_text(encoding="utf-8")


if not PLAIN:
    mcp.resource("retail://sales/dictionary", mime_type="text/plain")(dictionary)


@mcp.prompt()
def monthly_brief(month: str) -> str:
    """A ready-made request: a five-line sales brief of one month (YYYY-MM) for a manager."""
    return (
        f"Write a five-line sales brief for {month}, for a commercial manager. Use sales_summary "
        "for the month and for the same month one year earlier if the data holds it, "
        "top_products for the month, and sales_by_country. Give each figure in GBP with the "
        "number of orders it rests on. Say net sales first. Do not explain causes the data "
        "cannot show."
    )


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
