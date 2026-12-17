"""The agents, with a scripted stand-in for the model: no network, no cost.

What is tested is everything the agents own: the loop, the tools reaching the real server,
errors going back to the model, the approval pause, the stop, the check of the answer.
What is NOT tested here is whether a real model answers well: that is the job of evals/.
"""

import json

from fakes import FakeAnthropic, FakeChatModel, step_text, step_tools

from agents import agent_by_hand, agent_langgraph, common

NOVEMBER = ("sales_summary", {"start": "2011-11-01", "end": "2011-11-30"})


def test_by_hand_runs_the_loop_and_returns_errors_to_the_model(bridge, expected):
    fake = FakeAnthropic([step_tools(("load_skill", {"name": "retail-sales-analyst"})),
                          step_tools(NOVEMBER, ("sales_summary", {"start": "bad", "end": "x"})),
                          step_text("Net sales of GBP 1,432,734.99.")])
    record = agent_by_hand.answer("How much in November 2011?", client=fake, bridge=bridge, write_cost=False)
    assert record["answer"] == "Net sales of GBP 1,432,734.99." and record["model_calls"] == 3
    assert [(call["tool"], call["error"]) for call in record["tool_calls"]] == [
        ("load_skill", False), ("sales_summary", False), ("sales_summary", True)]
    assert json.loads(record["tool_calls"][1]["result"])["net_sales"] == expected["nov_2011"]["net"]
    sent = [m for m in fake.requests[2]["messages"] if m["role"] == "user" and isinstance(m["content"], list)]
    results = sent[-1]["content"]                                    # both results in ONE message
    assert [block["is_error"] for block in results] == [False, True]
    assert record["usd"] == common.cost_usd(record["model"], 3000, 300)


def test_the_three_setups_give_the_model_more_and_more(bridge):
    sizes = {}
    for setup in common.SETUPS:
        fake = FakeAnthropic([step_text("1")])
        agent_by_hand.answer("q", setup=setup, client=fake, bridge=bridge, write_cost=False)
        sizes[setup] = (len(fake.requests[0]["system"]), len(fake.requests[0]["tools"]))
    assert sizes["tools"][1] == sizes["dictionary"][1] == 8 and sizes["skill"][1] == 10
    assert "Skills available" in common.system_prompt("skill", "x", "d") and "Skills available" not in common.system_prompt("dictionary", "x", "d")


def test_langgraph_sends_back_an_answer_without_a_figure_once(bridge):
    fake = FakeChatModel([step_tools(NOVEMBER), step_text("Sales were good."), step_text("Net sales of GBP 1,432,734.99.")])
    record = agent_langgraph.answer("How much?", llm=fake, bridge=bridge, write_cost=False)
    assert record["answer"] == "Net sales of GBP 1,432,734.99." and record["model_calls"] == 3


def test_langgraph_pauses_for_a_person_before_free_sql(bridge):
    asked = []
    count = ("run_select", {"sql": "SELECT count(*) FROM sales_lines"})
    fake = FakeChatModel([step_tools(count), step_text("I could not check: 0 queries ran.")])
    record = agent_langgraph.answer("q", llm=fake, bridge=bridge, approval="ask",
                                    decide=lambda request: (asked.append(request), "no")[1], write_cost=False)
    assert asked == [{"tool": "run_select", "arguments": count[1]}]
    assert record["tool_calls"][0]["error"] and "refused" in record["tool_calls"][0]["result"]

    fake = FakeChatModel([step_tools(count), step_text("1,038,804 lines.")])
    record = agent_langgraph.answer("q", llm=fake, bridge=bridge, approval="ask", decide=lambda request: "yes", write_cost=False)
    assert not record["tool_calls"][0]["error"] and "1038804" in record["tool_calls"][0]["result"]


def test_langgraph_stops_a_model_that_never_answers(bridge):
    fake = FakeChatModel([step_tools(("data_coverage", {}))] * 12)
    record = agent_langgraph.answer("q", llm=fake, bridge=bridge, write_cost=False)
    assert record["answer"].startswith("Stopped") and record["model_calls"] == common.MAX_TURNS


def test_the_code_agent_runs_a_program_and_its_sandbox_blocks_imports(bridge, expected):
    from smolagents import Model
    from smolagents.models import ChatMessage
    from smolagents.monitoring import TokenUsage

    from agents import agent_code

    class Scripted(Model):
        def __init__(self, outputs):
            super().__init__()
            self.outputs, self.model_id = list(outputs), "scripted"

        def generate(self, messages, stop_sequences=None, **_):
            return ChatMessage(role="assistant", content=self.outputs.pop(0),
                               token_usage=TokenUsage(input_tokens=1000, output_tokens=100))

    program = ("Thought: two calls, then arithmetic.\n<code>\n"
               "a = sales_summary(start='2011-07-01', end='2011-09-30')\n"
               "b = sales_summary(start='2010-07-01', end='2010-09-30')\n"
               "final_answer(round((a['net_sales'] - b['net_sales']) / b['net_sales'] * 100, 2))\n</code>")
    record = agent_code.answer("Compare the third quarters.", llm=Scripted([program]), bridge=bridge, write_cost=False)
    assert float(record["answer"]) == expected["q3"]["change_pct"] and len(record["tool_calls"]) == 2

    escape = "Thought: read the disk.\n<code>\nimport os\nfinal_answer(os.listdir('/'))\n</code>"
    give_up = "Thought: not allowed.\n<code>\nfinal_answer('I cannot do that.')\n</code>"
    record = agent_code.answer("x", llm=Scripted([escape, give_up]), bridge=bridge, write_cost=False)
    assert record["answer"] == "I cannot do that."
    assert "run_select" not in [tool.name for tool in agent_code.make_tools(bridge, common.Meter("m", "code"), True, print)]


def test_the_budget_stops_before_the_model_is_called(bridge, monkeypatch):
    import pytest
    monkeypatch.setattr(common, "spent", lambda: 31.0)
    with pytest.raises(common.BudgetReached):
        agent_by_hand.answer("q", client=FakeAnthropic([step_text("1")]), bridge=bridge, write_cost=False)


def test_the_money_limit_written_in_the_env_file_is_used(monkeypatch, tmp_path):
    # Found by an independent AI review on 17 December 2026: the limit was read when the module
    # was imported, before the .env file was loaded, so a limit written there was ignored.
    monkeypatch.setattr(common, "BUDGET_USD", 30.0)
    monkeypatch.setattr(common, "ROOT", tmp_path)
    (tmp_path / ".env").write_text("RETAIL_BUDGET_USD=1\n", encoding="utf-8")
    monkeypatch.delenv("RETAIL_BUDGET_USD", raising=False)
    common.load_env()
    monkeypatch.delenv("RETAIL_BUDGET_USD", raising=False)       # load_env put it in the environment: take it out again
    assert common.BUDGET_USD == 1.0


def test_a_run_given_up_while_it_waits_is_still_in_the_cost_log(bridge, monkeypatch, tmp_path):
    monkeypatch.setattr(common, "COST_LOG", tmp_path / "cost.jsonl")
    count = ("run_select", {"sql": "SELECT count(*) FROM sales_lines"})
    session = agent_langgraph.Session("q", llm=FakeChatModel([step_tools(count), step_text("1,038,804 lines.")]),
                                      bridge=bridge, approval="ask")
    assert session.pending and len((tmp_path / "cost.jsonl").read_text().splitlines()) == 1
    session.resume("yes")
    lines = [json.loads(line) for line in (tmp_path / "cost.jsonl").read_text().splitlines()]
    assert len(lines) == 2 and round(sum(line["usd"] for line in lines), 6) == session.record["usd"]
