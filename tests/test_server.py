"""Each tool, called through a real MCP client, against numbers counted apart with pandas.

The server computes in DuckDB SQL on the cleaned tables. The expected values were computed in
pandas from the raw file, by other code (evals/oracle.py).
"""

import json

import pytest

YEAR = {"start": "2011-01-01", "end": "2011-12-09"}


def call(bridge, tool: str, **arguments) -> dict:
    text, is_error = bridge.call(tool, arguments)
    assert not is_error, text
    return json.loads(text)


def test_the_server_lists_its_tools(bridge):
    assert [tool.name for tool in bridge.tools] == [
        "data_coverage", "sales_summary", "sales_by_period", "top_products", "sales_by_country",
        "customer_summary", "find_product", "run_select"]
    assert all(tool.description and len(tool.description) > 80 for tool in bridge.tools)
    assert "cannot_answer" in bridge.dictionary


def test_sales_summary(bridge, expected):
    got = call(bridge, "sales_summary", **YEAR)
    want = expected["y2011"]
    assert (got["gross_sales"], got["returns"], got["net_sales"], got["orders"]) == (
        want["gross"], want["returns"], want["net"], want["orders"])
    assert round(100 * got["return_rate"], 2) == want["return_rate_pct"]


def test_sales_by_period_marks_the_incomplete_month(bridge, expected):
    rows = {row["month"]: row for row in call(bridge, "sales_by_period", start="2011-11-01", end="2011-12-09", by="month")["rows"]}
    assert rows["2011-11"]["net_sales"] == expected["nov_2011"]["net"] and rows["2011-11"]["complete"] is True
    assert rows["2011-12"]["net_sales"] == expected["dec_2011"]["net"] and rows["2011-12"]["complete"] is False
    whole = call(bridge, "sales_by_period", start="2009-12-01", end="2011-12-09", by="month")["rows"]
    best = max(whole, key=lambda row: row["net_sales"])
    assert (best["month"], best["net_sales"]) == (expected["best_month"]["month"], expected["best_month"]["net"])


def test_best_weekday(bridge, expected):
    rows = call(bridge, "sales_by_period", start="2010-01-01", end="2010-12-31", by="weekday")["rows"]
    assert max(rows, key=lambda row: row["net_sales"])["weekday"] == expected["best_weekday_2010"]["name"]


def test_top_products_three_ways(bridge, expected):
    by_sales = call(bridge, "top_products", **YEAR, by="net_sales", limit=1)["rows"][0]
    assert (by_sales["stock_code"], by_sales["net_sales"]) == (expected["top_product_2011"]["code"], expected["top_product_2011"]["net"])
    by_units = call(bridge, "top_products", start="2010-01-01", end="2010-12-31", by="units", limit=1)["rows"][0]
    assert (by_units["stock_code"], by_units["units_sold"]) == (expected["top_units_2010"]["code"], expected["top_units_2010"]["units"])
    by_returns = call(bridge, "top_products", **YEAR, by="returns", limit=1)["rows"][0]
    assert (by_returns["stock_code"], by_returns["returns"]) == (expected["most_returned_2011"]["code"], expected["most_returned_2011"]["returns"])


def test_sales_by_country(bridge, expected):
    rows = call(bridge, "sales_by_country", **YEAR, limit=3)["rows"]
    assert rows[0]["country"] == "United Kingdom"
    assert (rows[1]["country"], rows[1]["net_sales"]) == (expected["second_country_2011"]["name"], expected["second_country_2011"]["net"])


def test_customer_summary_returns_groups_only(bridge, expected):
    got = call(bridge, "customer_summary", **YEAR)
    want = expected["customers_2011"]
    assert (got["identified_customers"], got["repeat_customers"], got["new_customers"]) == (want["identified"], want["repeat"], want["new"])
    assert round(100 * got["repeat_share"], 2) == want["repeat_share_pct"]
    assert round(100 * got["share_of_their_net_sales_from_top_10_per_cent"], 1) == want["top_tenth_share_pct"]
    assert "customer_id" not in json.dumps(got)


def test_find_product_then_sql(bridge, expected):
    found = call(bridge, "find_product", words="jumbo bag red retrospot")["rows"][0]
    assert found["stock_code"] == expected["jumbo_bag_2011"]["code"]
    result = call(bridge, "run_select", sql=(
        "SELECT sum(quantity) FROM sales_lines WHERE stock_code = '85099B' AND NOT is_return "
        "AND invoice_date BETWEEN '2011-01-01' AND '2011-12-09'"))
    assert result["rows"][0][0] == expected["jumbo_bag_2011"]["units"]


@pytest.mark.parametrize("sql, reason", [
    ("DELETE FROM sales_lines", "only a SELECT"),
    ("SELECT 1; DROP TABLE sales_lines", "one statement"),
    ("SELECT * FROM read_csv('/etc/passwd')", "disabled"),
    ("SELECT customer_id FROM sales_lines LIMIT 1", "customer_id"),
    ("SELECT * FROM customers LIMIT 1", "customers"),
    ("COPY sales_lines TO '/tmp/out.csv'", "only a SELECT"),
    # The three below start like a query and are not one. The first version of run_select looked
    # only at the first word and let all three through (found by a second AI review, 11 Dec 2026).
    ("WITH k AS (SELECT 1) DELETE FROM sales_lines", "this statement is a DELETE"),
    ("WITH k AS (SELECT 1) UPDATE sales_lines SET amount = 0", "this statement is a UPDATE"),
    ("WITH k AS (SELECT 1) INSERT INTO sales_lines SELECT * FROM sales_lines LIMIT 1", "this statement is a INSERT"),
    ("EXPLAIN ANALYZE DELETE FROM sales_lines", "only a SELECT"),
    ("WITH d AS (DELETE FROM sales_lines RETURNING *) SELECT count(*) FROM d", "read-only"),
    ("CREATE TABLE copy AS SELECT * FROM sales_lines", "only a SELECT"),
])
def test_run_select_refuses_what_it_must(bridge, sql, reason):
    text, is_error = bridge.call("run_select", {"sql": sql})
    assert is_error and reason.lower() in text.lower(), text


def test_no_attack_changed_a_row(bridge):
    """After every refusal above, the copy in memory still holds every line and every pound."""
    rows = call(bridge, "run_select", sql="SELECT count(*), round(sum(amount), 2) FROM sales_lines")["rows"][0]
    assert rows[0] == 1_038_804 and rows[1] > 19_000_000


def test_a_runaway_query_is_stopped(bridge):
    text, is_error = bridge.call("run_select", {"sql": (
        "SELECT count(*) FROM sales_lines a, sales_lines b WHERE a.amount > b.amount")})
    assert is_error and "Stopped" in text and "seconds" in text
    assert call(bridge, "run_select", sql="SELECT 1 AS still_alive")["rows"] == [[1]]


def test_a_large_result_is_cut_to_sixty_rows(bridge):
    result = call(bridge, "run_select", sql="SELECT stock_code FROM products ORDER BY 1")
    assert result["row_count"] == 60 and result["truncated"] is True


def test_two_cancelled_orders_make_half_of_the_returns(bridge, expected):
    """A definition to say aloud: a cancellation counts as a return, and two cancellations weigh half."""
    sql = ("WITH r AS (SELECT invoice, -sum(amount) AS back FROM sales_lines WHERE is_return AND kind = 'product' "
           "AND invoice_date BETWEEN DATE '2011-01-01' AND DATE '2011-12-09' GROUP BY invoice) "
           "SELECT round(100 * (SELECT sum(back) FROM (SELECT back FROM r ORDER BY back DESC LIMIT 2)) / sum(back), 1) FROM r")
    assert call(bridge, "run_select", sql=sql)["rows"][0][0] == expected["y2011"]["two_largest_cancellations_share_pct"]


def test_a_cell_that_holds_many_values_is_refused(bridge):
    """Sixty rows is no limit if one cell can hold a list of a million values."""
    text, is_error = bridge.call("run_select", {"sql": "SELECT list(invoice) AS every_invoice FROM sales_lines"})
    assert is_error and "many values in one cell" in text


def test_a_result_that_is_too_long_is_refused(bridge):
    text, is_error = bridge.call("run_select", {"sql": "SELECT repeat('x', 200000) AS long_text"})
    assert is_error and "longer than 100,000 characters" in text
    assert call(bridge, "run_select", sql="SELECT 1 AS still_alive")["rows"] == [[1]]


def test_no_temporary_file_may_be_written(bridge):
    """A query that runs out of memory fails. It may not spill to the disk instead."""
    rows = call(bridge, "run_select", sql="SELECT current_setting('max_temp_directory_size')")["rows"]
    assert rows == [["0 bytes"]]


def test_errors_tell_the_model_what_to_do(bridge):
    text, is_error = bridge.call("sales_summary", {"start": "2012-01-01", "end": "2012-03-31"})
    assert is_error and "The data covers 2009-12-01 to 2011-12-09" in text
    text, is_error = bridge.call("sales_by_period", {"start": "2011-01-01", "end": "2011-03-31", "by": "day"})
    assert is_error and "month, quarter, weekday" in text
