"""The chart: drawn from the rows a tool returned, by fixed rules, with no model in between."""

import json

from agents import charts


def test_sales_by_month_are_drawn_on_net_sales_and_a_short_month_is_said(bridge):
    arguments = {"start": "2011-09-01", "end": "2011-12-09", "by": "month"}
    text, _ = bridge.call("sales_by_period", arguments)
    series = charts.series_of("sales_by_period", arguments, text)
    assert series["label"] == "month" and series["value"] == "net_sales" and series["money"]
    assert [point[0] for point in series["points"]] == ["2011-09", "2011-10", "2011-11", "2011-12"]
    rows = {row["month"]: row["net_sales"] for row in json.loads(text)["rows"]}
    assert all(rows[label] == value for label, value in series["points"])      # the tool's own numbers, untouched
    assert "2011-12" in series["note"] and series["period"] == "2011-09-01 to 2011-12-09"


def test_weekdays_over_a_few_days_are_not_drawn(bridge):
    # From 1 to 9 December 2011 a Thursday and a Friday occur twice: their bars would be taller for that alone.
    short = {"start": "2011-12-01", "end": "2011-12-09", "by": "weekday"}
    assert charts.series_of("sales_by_period", short, bridge.call("sales_by_period", short)[0]) is None
    year = {"start": "2011-01-01", "end": "2011-12-09", "by": "weekday"}
    assert charts.series_of("sales_by_period", year, bridge.call("sales_by_period", year)[0])["label"] == "weekday"


def test_top_products_are_drawn_on_what_they_were_ranked_by(bridge):
    arguments = {"start": "2011-01-01", "end": "2011-12-09", "by": "returns", "limit": 5}
    text, _ = bridge.call("top_products", arguments)
    series = charts.series_of("top_products", arguments, text)
    assert series["value"] == "returns" and len(series["points"]) == 5
    assert series["points"][0][0].endswith("(23843)")                          # the order of the tool is kept
    units = {"start": "2011-01-01", "end": "2011-12-09", "by": "units", "limit": 5}
    series = charts.series_of("top_products", units, bridge.call("top_products", units)[0])
    assert series["value"] == "units_sold" and not series["money"] and len(series["points"]) == 5


def test_an_open_query_is_drawn_on_its_first_column_of_numbers_in_the_order_of_the_hours(bridge):
    sql = ("SELECT hour(invoice_ts) AS hour, count(DISTINCT invoice) AS orders FROM sales_lines "
           "WHERE kind = 'product' AND NOT is_return GROUP BY 1 ORDER BY 2 DESC")
    text, _ = bridge.call("run_select", {"sql": sql})
    series = charts.series_of("run_select", {"sql": sql}, text)
    assert series["label"] == "hour" and series["value"] == "orders" and not series["money"]
    hours = [int(point[0]) for point in series["points"]]
    assert hours == sorted(hours) and dict(series["points"])["12"] == 6369


def test_what_is_not_a_series_is_not_drawn(bridge):
    text, _ = bridge.call("sales_summary", {"start": "2011-11-01", "end": "2011-11-30"})
    assert charts.series_of("sales_summary", {}, text) is None                 # one figure, not a series
    two = {"start": "2011-11-01", "end": "2011-12-09", "by": "month"}
    assert charts.series_of("sales_by_period", two, bridge.call("sales_by_period", two)[0]) is None   # two bars say nothing
    words = json.dumps({"columns": ["a", "b"], "rows": [["x", "y"], ["z", "w"], ["u", "v"]], "truncated": False})
    assert charts.series_of("run_select", {}, words) is None                   # no column of numbers
    cut = json.dumps({"columns": ["a", "b"], "rows": [[i, i] for i in range(60)], "truncated": True})
    assert charts.series_of("run_select", {}, cut) is None                     # a result cut short would mislead
    twice = json.dumps({"columns": ["a", "b"], "rows": [["x", 1], ["x", 2], ["y", 3]], "truncated": False})
    assert charts.series_of("run_select", {}, twice) is None                   # the same label twice
    assert charts.series_of("run_select", {}, "SQL error: no such table") is None
    assert charts.series_of("find_product", {}, json.dumps({"rows": [{"a": 1}] * 5})) is None


def test_a_number_that_cannot_be_drawn_exactly_stops_the_chart():
    # One integer too large to convert broke the page, and broke it again at every reload.
    for bad in (170141183460469231731687303715884105727, 2**53, float("inf"), float("nan"), True):
        text = json.dumps({"columns": ["k", "v"], "rows": [["a", bad], ["b", 1], ["c", 2]], "truncated": False})
        assert charts.series_of("run_select", {}, text) is None, bad


def test_pounds_are_written_only_when_a_named_tool_says_so():
    # In an open query the model names the columns: count(*) AS net_sales is a count, not money.
    text = json.dumps({"columns": ["country", "net_sales"], "rows": [["a", 5], ["b", 7], ["c", 9]], "truncated": False})
    assert charts.series_of("run_select", {}, text)["money"] is False


def test_the_chart_is_of_the_last_query_not_of_one_the_model_gave_up():
    def result(n):
        return json.dumps({"columns": ["hr", "orders"], "rows": [[10, n], [11, n + 1], [12, n + 2]], "truncated": False})
    months = json.dumps({"by": "month", "rows": [{"month": m, "net_sales": 1.0} for m in ("2011-01", "2011-02", "2011-03")]})
    heard = [("run_select", {"sql": "wrong"}, result(7000), False), ("sales_by_period", {}, months, False),
             ("run_select", {"sql": "right"}, result(6000), False)]
    drawn = charts.charts_of(heard)
    assert [chart["tool"] for chart in drawn] == ["sales_by_period", "run_select"]
    assert drawn[1]["points"][0] == ["10", 6000]
    assert charts.charts_of([("run_select", {}, result(1), False), ("run_select", {}, result(2), True)]) == []
