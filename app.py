"""A page for people who do not use a terminal: ask the sales data in a browser.

    .venv/bin/streamlit run app.py                   # then open http://localhost:8501
    http://localhost:8501/?session=reference         # a saved session: no key, no network, no cost

The page adds nothing to what the agent can do. It is the LangGraph agent (agents/agent_langgraph.py)
behind a question box, and the data still comes only through the MCP server. What the page changes
is the approval. In a terminal the agent shows SQL and waits for yes or no, and a sales manager
cannot judge SQL. Here the request is shown as plain words, with facts read from the query itself
beside them (agents/approval.py), and the SQL is folded away for those who read it.

Only this computer can open the page (.streamlit/config.toml, checked again below). In live mode
the question and the tool results go to the model's API, exactly as from the terminal.

Streamlit runs this file again from the top after every click. What must survive a click (the
answers so far, the question in progress) is kept in `st.session_state`. The question in progress
is a `Session`: the graph saved its state when it stopped, so a click only tells it to go on.
"""

from __future__ import annotations

import json
import os
import re
import sys
import warnings
from pathlib import Path

import pandas as pd
import streamlit as st
from streamlit import runtime

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from agents import approval, charts, common
from agents.agent_langgraph import Session
from agents.mcp_bridge import Bridge

RUNS = ROOT / "runs"

# The example questions shown as buttons. Add one of your own here.
EXAMPLES = [
    "What were our net sales in November 2011?",
    "Which products came back most in 2011, in value?",
    "At which hour of the day do we take the most orders?",
    "What was our profit margin in 2011?",
]

MODELS = {"claude-haiku-5-5": "Haiku 5.5 (fastest, cheapest)", "claude-sonnet-5-5": "Sonnet 5.5",
          "claude-opus-5-5": "Opus 5.5 (largest)"}

# What each tool call means, for a reader who has never seen the code.
STEPS = {
    "load_skill": "read the written method (the Skill)",
    "read_skill_file": "read a reference file of the Skill",
    "data_coverage": "asked which period the data covers",
    "sales_summary": "asked for the sales of a period",
    "sales_by_period": "asked for the sales, period by period",
    "top_products": "asked for the top products",
    "sales_by_country": "asked for the sales by country",
    "customer_summary": "asked for the customer figures",
    "find_product": "searched a product by its name",
    "run_select": "ran a query of its own",
}
REFUSED = "A person refused this query"
# The real tables, by name, from the page of the data dictionary that the server also serves.
KNOWN_TABLES = approval.dictionary_tables((ROOT / "data_dictionary.yaml").read_text(encoding="utf-8"))


@st.cache_resource(show_spinner="Starting the data server...")
def shared_bridge() -> Bridge:
    """One MCP server for the page, started once. It refuses to start if the gate is closed."""
    return Bridge("skill")


class Listening:
    """The bridge to the server, with an ear. The agent keeps only the start of a long tool result.
    The chart needs all of it, so every result that passes is also kept here, whole."""

    def __init__(self, bridge) -> None:
        self._bridge, self.heard = bridge, []

    def __getattr__(self, name):
        return getattr(self._bridge, name)

    def call(self, name: str, arguments: dict) -> tuple[str, bool]:
        text, is_error = self._bridge.call(name, arguments)
        self.heard.append((name, arguments, text, is_error))
        return text, is_error


def times(count: int, one: str, many: str) -> str:
    return f"{count} {one if count == 1 else many}"


# --- drawing --------------------------------------------------------------------------------
# Every name, argument and sentence that comes from a model or from a query is shown through
# approval.code_span or approval.plain: a query can be written to carry Markdown.

def draw_steps(tool_calls: list[dict]) -> None:
    for number, call in enumerate(tool_calls, start=1):
        arguments = "the query shown above" if call["tool"] == "run_select" else \
            ", ".join(f"{key}={value}" for key, value in call["arguments"].items())
        note = ""
        if call["error"]:
            note = " **Refused: it did not run.**" if REFUSED in call["result"] else \
                " *It failed, and the error went back to the model.*"
        st.markdown(f"{number}. It {STEPS.get(call['tool'], 'called a tool')}: "
                    + approval.code_span(f"{call['tool']}({arguments})") + note)


def draw_request(request: dict, live: bool = False) -> None:
    """The approval card. With `live`, it has the two buttons. Without, it shows what was decided."""
    facts = request["facts"]
    names = lambda key: ", ".join(approval.code_span(name) for name in facts.get(key, []))
    with st.container(border=True):
        st.subheader("The assistant wants to run a query of its own")
        st.write("No ready-made tool answers this question, so it wrote a query. "
                 "**Nothing runs until somebody decides.**")

        st.markdown("**In plain words**")
        if request["words"]:
            st.markdown(approval.plain(request["words"]))
            st.caption("Written by a language model from the finished query. It can be wrong: "
                       "compare it with the facts below.")
        else:
            st.write("No explanation in words is available for this query. Decide from the facts below.")

        st.markdown("**What the query itself says**")
        if not facts["readable"]:
            st.warning("The database's parser does not read this as one plain query: "
                       + approval.code_span(facts["problem"]))
        else:
            st.markdown("- Tables it reads: " + (names("tables") or "none"))
            st.markdown("- Columns it names: " + (names("columns") or "none")
                        + (" (and it asks for every column of a table)" if facts["all_columns"] else ""))
            if facts.get("steps"):
                st.markdown("- Steps it builds for itself, by name: " + names("steps"))
            for name in facts.get("shadowed", []):
                st.warning("One of its own steps is named like the table " + approval.code_span(name)
                           + ". These facts cannot tell which of the two it reads.")
            for write in facts["writes"]:
                st.error(f"It contains a {write}: this is not a plain read.")
            for name in facts.get("files", []):
                st.error("It names a file where a table goes: " + approval.code_span(name)
                         + ". The server refuses to read files.")
            for name in facts["functions"]:
                st.warning("It calls the function " + approval.code_span(name) + " where a table goes. "
                           "If that reads a file, the server refuses it.")
        st.caption("Read from the query by the database's own parser. No model is involved in this part. "
                   "It says which tables and columns, not what the query means.")

        st.markdown("**Whatever is clicked**")
        st.write("The query can only read. Its result is kept small, it is stopped if it runs long, and "
                 "customer numbers are not in the copy of the data it sees. The server enforces this, not this page.")

        with st.expander("The query (SQL)"):
            st.code(request["sql"], language="sql")

        if live:
            # The key of the buttons belongs to THIS request. A second click that arrives late
            # (a double click, a slow page) carries the old key and cannot answer the next request.
            yes, no, _ = st.columns([1, 1, 4])
            if yes.button("Approve", type="primary", key=f"approve_{request['card']}"):
                decide("yes", request["card"])
            if no.button("Refuse", key=f"refuse_{request['card']}"):
                decide("no", request["card"])
        elif request.get("decision") in ("yes", "no"):
            who = f" by {request['by']}" if request.get("by") else ""
            st.markdown(f"**Approved{who}.** The query ran." if request["decision"] == "yes"
                        else f"**Refused{who}.** The query did not run.")
        else:
            st.markdown("**No decision is written in this saved file.**")


def draw_chart(chart: dict) -> None:
    """Bars drawn from the rows a tool returned (agents/charts.py). No model chose what is here."""
    try:
        frame = pd.DataFrame(chart["points"], columns=["label", "value"])
        wide = max(len(label) for label in frame["label"]) > 12        # long names read better on the side
        st.bar_chart(frame, x="label", y="value", x_label=chart["label"], y_label=chart["value"],
                     sort=False, horizontal=wide)
    except Exception:  # noqa: BLE001  (a chart that cannot be drawn must not take the answer with it)
        st.caption("A chart could not be drawn for this answer.")
        return
    st.caption("Drawn by the page from the rows that " + approval.code_span(chart["tool"]) + " returned: "
               + approval.code_span(chart["value"]) + (" (GBP)" if chart.get("money") else "") + " by "
               + approval.code_span(chart["label"]) + (f", {chart['period']}" if chart.get("period") else "")
               + ". No model chose these numbers. " + approval.plain(chart.get("note", "")))


def draw_record(record: dict) -> None:
    with st.chat_message("user"):
        st.markdown(approval.plain(record["question"]))
    for request in requests_of(record):
        draw_request(request)
    with st.chat_message("assistant"):
        st.markdown(approval.plain(record["answer"]))
        for chart in record.get("charts", []):
            draw_chart(chart)
        with st.expander("How it got there"):
            draw_steps(record["tool_calls"])
            st.caption(f"{MODELS.get(record['model'], record['model'])}, {times(record['model_calls'], 'call', 'calls')} "
                       f"to the model, {times(len(record['tool_calls']), 'tool call', 'tool calls')}, "
                       f"{record['seconds']} seconds, {record['usd'] * 100:.2f} US cents."
                       + (" The sentence in plain words is one more short call, logged apart." if record.get("requests") else ""))


def requests_of(record: dict) -> list[dict]:
    """The approval requests of a finished answer. A session saved before this page existed has
    none written down: they are rebuilt from its tool calls, without the words (no model here)
    and without saying who decided (the file does not say)."""
    if "requests" in record:
        return record["requests"]
    return [{"sql": call["arguments"].get("sql", ""), "words": "",
             "facts": approval.query_facts(call["arguments"].get("sql", ""), KNOWN_TABLES),
             "decision": "no" if REFUSED in call["result"] else "yes"}
            for call in record["tool_calls"] if call["tool"] == "run_select"]


# --- the question in progress ---------------------------------------------------------------

def start(question: str, model: str) -> bool:
    """Send the question to the agent. False when it could not even start (the reason is shown)."""
    state = st.session_state
    try:
        with st.spinner("Working..."):
            state.ears = Listening(state.get("bridge") or shared_bridge())
            state.session = Session(question, model=model, approval="ask", llm=state.get("llm"), bridge=state.ears)
            state.requests = []
            settle()
        return True
    except common.BudgetReached as stop:
        st.error(str(stop))
    except Exception as error:  # noqa: BLE001  (a page shows the problem, it does not crash)
        st.error("The question could not be answered: " + approval.code_span(error))
    drop()
    return False


def settle() -> None:
    """After the graph stopped: either a request waits for a person, or the answer is ready."""
    state = st.session_state
    session = state.session
    if session.pending:
        sql = str(session.pending["arguments"].get("sql", session.pending["arguments"]))
        try:
            words = state.get("explain", approval.explain_in_words)(sql, session.question)
        except Exception:  # noqa: BLE001  (no words is not a reason to stop: the facts remain)
            words = ""
        state.card += 1
        state.request = {"card": state.card, "sql": sql, "words": words,
                         "facts": approval.query_facts(sql, KNOWN_TABLES), "decision": None}
        return
    record = {**session.record, "requests": state.requests, "charts": charts.charts_of(state.ears.heard)}
    state.history.append(record)
    state.session = state.request = None
    if state.get("save_as"):
        RUNS.mkdir(exist_ok=True)
        with (RUNS / f"recorded_{state.save_as}.jsonl").open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")


def decide(verdict: str, card: int) -> None:
    state = st.session_state
    if not state.session or not state.request or state.request["card"] != card:
        return                                               # an answer to a request that is no longer the one shown
    state.requests.append({**state.request, "decision": verdict,
                           "by": state.get("decided_by", "a person at this page")})
    try:
        with st.spinner("Working..."):
            state.session.resume(verdict)
            settle()
    except Exception as error:  # noqa: BLE001
        drop()
        st.error("The question could not be answered: " + approval.code_span(error))
        return
    st.rerun()


def drop() -> None:
    """Give up the question in progress. What it cost so far is written to the cost log."""
    state = st.session_state
    if state.get("session"):
        state.session.close()
    state.session = state.request = None


# --- the page -------------------------------------------------------------------------------

def page() -> None:
    st.set_page_config(page_title="Ask the sales data", layout="centered")
    if runtime.exists() and st.get_option("server.address") not in ("localhost", "127.0.0.1", "::1"):
        st.error("This page has no login, so it must answer on this computer only. Start it from the "
                 "project folder, or add `--server.address localhost` to the command.")
        st.stop()
    state = st.session_state
    state.setdefault("history", [])
    state.setdefault("session", None)
    state.setdefault("request", None)
    state.setdefault("card", 0)

    saved = sorted(path.stem.removeprefix("recorded_") for path in RUNS.glob("recorded_*.jsonl"))
    state.setdefault("saved_at_start", saved)
    asked_for = st.query_params.get("session", "")

    with st.sidebar:
        st.header("Settings")
        mode = st.radio("Mode", ["Ask live", "Replay a saved session"], index=1 if asked_for in saved else 0)
        if mode == "Ask live":
            common.load_env()
            model = st.selectbox("Model", list(MODELS), format_func=MODELS.get)
            name = re.sub(r"[^a-z0-9_]", "", st.text_input(
                "Save the answers as (optional)", help="A name, to replay this session later.").lower())
            if name in state.saved_at_start:
                st.warning("A saved session already has this name. Choose another: nothing is saved under it.")
                name = ""
            state.save_as = name
            st.metric("Spent so far", f"{common.spent():.2f} USD", help=f"The project stops at {common.BUDGET_USD:.0f} USD.")
        else:
            chosen = st.selectbox("Session", saved, index=saved.index(asked_for) if asked_for in saved else 0)
            st.caption("A saved session: no key, no network, no cost.")

    st.title("Ask the sales data")
    st.caption("One UK online retailer, 1 December 2009 to 9 December 2011 (public data: UCI Online Retail II). "
               "Every figure comes from checked tables, through the project's MCP server.")
    if asked_for and asked_for not in saved:
        st.warning("There is no saved session named " + approval.code_span(asked_for) + ". The saved ones are on the left.")

    if mode == "Replay a saved session":
        for line in (RUNS / f"recorded_{chosen}.jsonl").read_text(encoding="utf-8").splitlines():
            draw_record(json.loads(line))
        return

    if not os.environ.get("ANTHROPIC_API_KEY") and not state.get("llm"):
        st.info("No API key was found. To ask live, copy `.env.example` to `.env` in the project folder and put "
                "your key after `ANTHROPIC_API_KEY=`. Or choose \"Replay a saved session\" on the left: it needs no key.")
        return

    for record in state.history:
        draw_record(record)

    if state.session and state.request:                      # a query waits for a person
        with st.chat_message("user"):
            st.markdown(approval.plain(state.session.question))
        draw_request(state.request, live=True)
        st.chat_input("Decide on the query above first.", disabled=True)
        return

    question = st.chat_input("Ask about the retailer's sales")
    with st.expander("Example questions", expanded=not state.history):
        for example in EXAMPLES:
            if st.button(example, key=example):
                question = example
    if question:
        with st.chat_message("user"):
            st.markdown(approval.plain(question))
        if start(question, model):
            st.rerun()


page()
