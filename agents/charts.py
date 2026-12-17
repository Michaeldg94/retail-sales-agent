"""A chart drawn from the rows a tool returned, and from nothing else.

The assistant answers in sentences and tables, and a sentence can be wrong while the table
under it is right: on 17 December 2026 the smallest model wrote "about 70%" where the rows it
had just read give 78 per cent (runs/recorded_first.jsonl). A chart made by the page from those
same rows cannot drift from them. So no model chooses what is drawn here, how it is labelled, or which numbers go in:

    series_of(tool, arguments, text)    one tool result -> a series worth drawing, or None

The rules are fixed and small. A named tool that returns rows is drawn on the figure it was
asked to rank or split by. The open query tool is drawn only when its first column can label
the bars and another column holds numbers. A single figure, two rows, a search result or a
result that was cut short is not drawn: no chart is better than a misleading one.

An independent AI review of 17 December 2026 found five ways the first version could mislead
or break (a number too large to draw, a chart kept from a query the model had given up, a
"(GBP)" taken from a column name the model chose, a ranking by units never drawn, weekdays over
a few days): each has a test in tests/test_charts.py.
"""

from __future__ import annotations

import json
import math
from datetime import date

MIN_POINTS, MAX_POINTS = 3, 60

# For each named tool that returns rows: the column that labels a bar, and the figure to draw.
# A function gets the whole result, because the answer depends on how the tool was asked.
NAMED = {
    "sales_by_period": (lambda result: result.get("by"), lambda result: "net_sales"),
    "top_products": (lambda result: "description",
                     lambda result: {"units": "units_sold"}.get(result.get("ranked_by"), result.get("ranked_by") or "net_sales")),
    "sales_by_country": (lambda result: "country", lambda result: "net_sales"),
}
MONEY = {"net_sales", "gross_sales", "returns", "amount"}


def _number(value) -> bool:
    """A number that can be drawn: not true or false, not infinite, and small enough to be exact
    in a browser. One integer too large would otherwise break the page for good."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and abs(value) < 2**53


def _days(result: dict) -> int | None:
    try:
        return (date.fromisoformat(result["end"]) - date.fromisoformat(result["start"])).days + 1
    except (KeyError, TypeError, ValueError):
        return None


def series_of(tool: str, arguments: dict, text: str) -> dict | None:
    """The series to draw for one tool result, or None when there is nothing honest to draw.

    Returns `tool`, `label` and `value` (the two column names), `points` (label, number) in the
    order the tool gave them (by number when the labels are numbers, such as hours), `period`
    (the dates the tool was asked for, or an empty string), `money` (the figure is in pounds)
    and `note` (what a reader must know before reading the bars, or an empty string).
    """
    try:
        result = json.loads(text)
    except (TypeError, ValueError):
        return None
    if not isinstance(result, dict) or not isinstance(result.get("rows"), list):
        return None
    rows, note = result["rows"], ""

    if tool == "run_select":
        columns = result.get("columns") or []
        if result.get("truncated") or len(columns) < 2 or not all(isinstance(row, list) and len(row) == len(columns) for row in rows):
            return None
        chosen = next((index for index in range(1, len(columns)) if rows and all(_number(row[index]) for row in rows)), None)
        if chosen is None:
            return None
        label, value = str(columns[0]), str(columns[chosen])
        points = [(row[0], row[chosen]) for row in rows]
        if len(columns) > 2:
            note = f"The query returned {len(columns)} columns. The bars show the first one that holds numbers."
    elif tool in NAMED:
        label, value = (pick(result) for pick in NAMED[tool])
        if not label or not value or not all(isinstance(row, dict) and label in row and _number(row.get(value)) for row in rows):
            return None
        if tool == "top_products" and not all("stock_code" in row for row in rows):
            return None
        # two articles can carry the same description: the stock code tells them apart
        name = (lambda row: f"{row[label]} ({row['stock_code']})") if tool == "top_products" else (lambda row: row[label])
        points = [(name(row), row[value]) for row in rows]
        days = _days(result)
        if label == "weekday" and days is not None and days < 56 and days % 7:
            return None                                   # over a few days some weekdays occur more often: the bars would lie
        partial = [str(row[label]) for row in rows if row.get("complete") is False]
        if partial:
            note = "The dates cover only part of: " + ", ".join(partial) + ". Do not compare that bar with a full one."
    else:
        return None

    labels = [point[0] for point in points]
    if not MIN_POINTS <= len(points) <= MAX_POINTS or len(set(map(str, labels))) != len(labels) or any(label is None for label in labels):
        return None
    if all(_number(label) for label in labels):
        points.sort(key=lambda point: point[0])           # hours, weekdays by number: in their natural order
    period = f"{result['start']} to {result['end']}" if result.get("start") and result.get("end") else ""
    # "(GBP)" only for a named tool: in an open query the model chose the column's name
    return {"tool": tool, "label": label, "value": value, "period": period, "money": tool in NAMED and value in MONEY,
            "points": [[str(point[0]), point[1]] for point in points], "note": note}


def charts_of(heard: list[tuple]) -> list[dict]:
    """The series of one answer, from every tool result that was heard: (tool, arguments, text, is_error).

    One chart for each tool at most, and it is the LAST result of that tool: when a model tries a
    query, gives it up and writes another, the answer rests on the last one, and the first must
    not stand beside it under the same caption. At most two charts: a page, not a report."""
    last = {}
    for tool, arguments, text, is_error in heard:
        series = None if is_error else series_of(tool, arguments, text)
        last.pop(tool, None)                              # a later call of the same tool replaces the earlier one
        if series:
            last[tool] = series
    return list(last.values())[-2:]
