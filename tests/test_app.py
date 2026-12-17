"""The page (app.py), driven without a browser by Streamlit's own test client, and without a cent:
the model is the scripted stand-in of tests/fakes.py, the server and the tables are the real ones."""

from pathlib import Path

import pytest
from fakes import FakeChatModel, step_text, step_tools
from streamlit.testing.v1 import AppTest

from agents import common

ROOT = Path(__file__).resolve().parents[1]
COUNT = ("run_select", {"sql": "SELECT count(*) FROM sales_lines"})


def shown(page) -> str:
    """Every text the page drew, in one string."""
    parts = [*page.markdown, *page.subheader, *page.caption, *page.title, *page.error, *page.warning, *page.info]
    return "\n".join(str(part.value) for part in parts)


@pytest.fixture(autouse=True)
def answers_on_this_computer_only():
    """The page refuses to draw unless it answers on this computer only. The tests say where it answers
    themselves, so that they do not depend on the folder they are started from."""
    from streamlit import config
    before = config.get_option("server.address")
    config.set_option("server.address", "localhost")
    yield
    config.set_option("server.address", before)


def press(page, what: str):
    """Click the Approve or the Refuse button of the request on screen (its key ends with its number)."""
    return next(button for button in page.button if button.key.startswith(what)).click().run()


@pytest.fixture
def live(bridge, tmp_path, monkeypatch):
    """The page in live mode with a scripted model. Returns a function: script -> page.
    No real key is ever loaded here: a stand-in forgotten by a test would fail, not spend."""
    monkeypatch.setattr(common, "COST_LOG", tmp_path / "cost.jsonl")
    monkeypatch.setattr(common, "load_env", lambda: None)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-key")

    def open_page(script: list[dict]):
        page = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
        page.session_state["llm"] = FakeChatModel(script)
        page.session_state["bridge"] = bridge
        page.session_state["explain"] = lambda sql, question: "It counts every sales line."
        return page.run()
    return open_page


def test_the_replay_shows_a_saved_session_with_no_model_and_no_server():
    page = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    page.query_params["session"] = "reference"
    page.run()
    assert not page.exception
    text = shown(page)
    assert "9,032,385" in text                                           # the first saved answer
    assert "The assistant wants to run a query of its own" in text       # the saved open query, as a card
    assert "`sales_lines`" in text and "Approved" in text and "The query ran." in text
    assert not [button for button in page.button if button.key.startswith(("approve", "refuse"))]


def test_a_question_answered_by_a_named_tool_needs_no_approval(live):
    page = live([step_tools(("sales_summary", {"start": "2011-11-01", "end": "2011-11-30"})),
                 step_text("Net sales were GBP 1,432,734.99.")])
    page.chat_input[0].set_value("Net sales in November 2011?").run()
    assert not page.exception
    record = page.session_state["history"][0]
    assert record["answer"] == "Net sales were GBP 1,432,734.99." and record["requests"] == []
    assert "asked for the sales of a period" in shown(page)


def test_an_open_query_waits_for_a_click_and_a_refusal_keeps_it_from_running(live):
    page = live([step_tools(COUNT), step_text("I could not check: 0 queries ran.")])
    page.chat_input[0].set_value("How many lines?").run()
    assert not page.exception
    text = shown(page)
    assert "It counts every sales line." in text and "`sales_lines`" in text
    assert page.session_state["session"].meter.tool_calls == []          # nothing ran while it waits
    assert page.session_state["history"] == []

    press(page, "refuse")
    record = page.session_state["history"][0]
    assert record["tool_calls"][0]["error"] and "refused" in record["tool_calls"][0]["result"]
    assert record["requests"][0]["decision"] == "no" and record["requests"][0]["by"] == "a person at this page"
    assert "The query did not run." in shown(page)


def test_an_approved_open_query_runs_through_the_server(live):
    page = live([step_tools(COUNT), step_text("There are 1,038,804 lines.")])
    page.chat_input[0].set_value("How many lines?").run()
    press(page, "approve")
    assert not page.exception
    record = page.session_state["history"][0]
    assert not record["tool_calls"][0]["error"] and "1038804" in record["tool_calls"][0]["result"]
    assert record["requests"][0]["decision"] == "yes" and record["requests"][0]["facts"]["tables"] == ["sales_lines"]


def test_two_open_queries_need_two_clicks_and_an_old_click_cannot_answer_the_next(live):
    # Found by an independent AI review on 17 December 2026: every card had the same button key,
    # so a second click that arrived late could approve a query that nobody had read.
    other = ("run_select", {"sql": "SELECT count(*) FROM products"})
    page = live([step_tools(COUNT, other), step_text("1,038,804 lines. The products I could not count.")])
    page.chat_input[0].set_value("How many lines and how many products?").run()
    first = [button.key for button in page.button if button.key.startswith("approve")]
    press(page, "approve")
    second = [button.key for button in page.button if button.key.startswith("approve")]
    assert len(first) == len(second) == 1 and first != second            # a new request, a new key
    assert page.session_state["history"] == []                           # still waiting: one yes is not two
    assert "`products`" in shown(page)
    press(page, "refuse")
    record = page.session_state["history"][0]
    ran, refused = record["tool_calls"]
    assert not ran["error"] and "1038804" in ran["result"]
    assert refused["error"] and "refused" in refused["result"]
    assert [request["decision"] for request in record["requests"]] == ["yes", "no"]


def test_the_money_spent_before_a_request_is_logged_even_if_nobody_answers_it(live, tmp_path):
    page = live([step_tools(COUNT), step_text("never reached")])
    page.chat_input[0].set_value("How many lines?").run()
    assert page.session_state["request"] is not None
    lines = (tmp_path / "cost.jsonl").read_text().splitlines()
    assert len(lines) == 1 and '"agent": "langgraph"' in lines[0]        # the first call to the model, already counted


def test_a_link_to_a_session_that_does_not_exist_says_so(live):
    page = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    page.query_params["session"] = "nosuchsession"
    page.session_state["llm"] = FakeChatModel([])
    page.run()
    assert "There is no saved session named `nosuchsession`" in shown(page)


def test_the_page_refuses_to_draw_when_other_computers_could_open_it(monkeypatch):
    from streamlit import config, runtime
    monkeypatch.setattr(runtime, "exists", lambda: True)
    config.set_option("server.address", "0.0.0.0")
    page = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    page.query_params["session"] = "reference"
    page.run()
    text = shown(page)
    assert "it must answer on this computer only" in text and "9,032,385" not in text


def test_a_series_from_a_tool_is_drawn_under_the_answer_from_the_tools_own_rows(live):
    months = ("sales_by_period", {"start": "2011-09-01", "end": "2011-12-09", "by": "month"})
    page = live([step_tools(months), step_text("Net sales were highest in November 2011: GBP 1,432,734.99.")])
    page.chat_input[0].set_value("Net sales by month this autumn?").run()
    assert not page.exception
    chart = page.session_state["history"][0]["charts"][0]
    assert chart["tool"] == "sales_by_period" and ["2011-11", 1432734.99] in chart["points"]
    assert "No model chose these numbers." in shown(page) and "2011-12" in shown(page)


@pytest.mark.parametrize("name", sorted(path.stem.removeprefix("recorded_") for path in (ROOT / "runs").glob("recorded_*.jsonl")))
def test_every_saved_session_replays(name):
    page = AppTest.from_file(str(ROOT / "app.py"), default_timeout=120)
    page.query_params["session"] = name
    page.run()
    assert not page.exception and "There is no saved session" not in shown(page)
