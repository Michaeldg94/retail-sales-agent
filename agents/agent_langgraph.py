"""Agent 2 of 4: the same job as a LangGraph graph. THIS IS THE ONE TO PRESENT.

    python -m agents.agent_langgraph "Which products came back most in 2011?"
    python -m agents.agent_langgraph "How many orders an hour?" --approval ask

The hand-written agent hides its steps inside one `for` loop. LangGraph makes the steps
visible: each step is a named box (a "node"), and the arrows between boxes are written down.

                  +---------+   asks for tools   +---------+        +-------+
    question ---> |  model  | -----------------> | approve | -----> | tools | --+
                  +---------+                    +---------+        +-------+   |
                       ^  |  plain text                                         |
                       |  v                                                     |
                       | +-------+   no figure, once                            |
                       +-| check |<---------------------------------------------+
                         +-------+ ---> answer                    (results go back to the model)

    model    the language model reads everything so far and either asks for tools or answers
    approve  a person says yes or no before the free SQL tool runs (when --approval ask)
    tools    the tools run through the MCP server, the results join the conversation
    check    a last look at the answer: it must hold a figure or say the data cannot answer

Why a graph is worth it for a client: every step has a name you can log, test, pause and
show. The pause before free SQL is one line here (`interrupt`), and the run resumes exactly
where it stopped because the graph saves its state after every step (the "checkpointer").
"""

from __future__ import annotations

import json
import sys
import uuid
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages
from langgraph.types import Command, interrupt

from . import common
from .mcp_bridge import Bridge

NEEDS_APPROVAL = {"run_select"}      # the one tool that can ask anything


class State(TypedDict):
    """What the graph remembers between two steps."""
    messages: Annotated[list[AnyMessage], add_messages]   # the conversation, only ever added to
    rounds: int                                           # how many times the model was asked
    refused: list[str]                                    # tool calls a person said no to
    reminded: bool                                        # whether the check already sent the answer back


def build_graph(llm, bridge: Bridge, system: str, meter: common.Meter, *, approval: str = "never", show=None):
    """Wire the four boxes together. `llm` is any chat model that already knows the tools."""
    show = show or (lambda line: None)

    def model(state: State) -> dict:
        common.check_budget()
        prompt = SystemMessage(content=[{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}])
        reply = llm.invoke([prompt, *state["messages"]])
        usage = getattr(reply, "usage_metadata", None) or {}
        details = usage.get("input_token_details") or {}
        cached, written = details.get("cache_read", 0) or 0, details.get("cache_creation", 0) or 0
        meter.add(usage.get("input_tokens", 0) - cached - written, usage.get("output_tokens", 0), cached, written)
        return {"messages": [reply], "rounds": state["rounds"] + 1}

    def after_model(state: State) -> str:
        last = state["messages"][-1]
        if getattr(last, "tool_calls", None):
            return "approve" if state["rounds"] < common.MAX_TURNS else "stop"
        return "check"

    def approve(state: State) -> dict:
        refused = []
        if approval == "ask":
            for call in state["messages"][-1].tool_calls:
                if call["name"] in NEEDS_APPROVAL:
                    # The graph stops here, saves itself, and waits for a person.
                    decision = interrupt({"tool": call["name"], "arguments": call["args"]})
                    if str(decision).lower() not in ("yes", "y", "approve", "true"):
                        refused.append(call["id"])
        return {"refused": refused}

    def tools(state: State) -> dict:
        results = []
        for call in state["messages"][-1].tool_calls:
            if call["id"] in state["refused"]:
                text, is_error = "A person refused this query. Answer with the named tools, or say what you could not check.", True
            elif call["name"] in ("load_skill", "read_skill_file"):
                text, is_error = common.run_skill_tool(call["name"], call["args"])
            else:
                text, is_error = bridge.call(call["name"], call["args"])
            meter.tool(call["name"], call["args"], text, is_error)
            show(f"  round {state['rounds']}: {call['name']}({json.dumps(call['args'], ensure_ascii=False)})"
                 + ("  -> ERROR" if is_error else ""))
            results.append(ToolMessage(content=text, tool_call_id=call["id"], status="error" if is_error else "success"))
        return {"messages": results}

    def check(state: State) -> dict:
        if common.looks_complete(text_of(state["messages"][-1])) or state["reminded"]:
            return {}
        return {"reminded": True, "messages": [HumanMessage(
            content="Your answer holds no figure. Give the figure with its period, or say plainly that the data cannot answer.")]}

    def after_check(state: State) -> str:
        return "model" if isinstance(state["messages"][-1], HumanMessage) else "done"

    def stop(state: State) -> dict:
        calls = state["messages"][-1].tool_calls
        closing = [ToolMessage(content="Not run: the limit of rounds was reached.", tool_call_id=call["id"]) for call in calls]
        return {"messages": [*closing, AIMessage(content="Stopped: ten rounds passed without a final answer.")]}

    graph = StateGraph(State)
    for name, node in [("model", model), ("approve", approve), ("tools", tools), ("check", check), ("stop", stop)]:
        graph.add_node(name, node)
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", after_model, {"approve": "approve", "check": "check", "stop": "stop"})
    graph.add_edge("approve", "tools")
    graph.add_edge("tools", "model")
    graph.add_conditional_edges("check", after_check, {"model": "model", "done": END})
    graph.add_edge("stop", END)
    return graph.compile(checkpointer=InMemorySaver())     # the state is saved after every step


def text_of(message) -> str:
    """The plain text of a model message, whatever shape its content has."""
    content = message.content
    if isinstance(content, str):
        return content.strip()
    return "".join(block.get("text", "") for block in content if isinstance(block, dict) and block.get("type") == "text").strip()


def make_llm(model: str, tools: list[dict]):
    """Claude through LangChain's Anthropic package, told which tools exist."""
    from langchain_anthropic import ChatAnthropic
    return ChatAnthropic(model=model, max_tokens=16000, output_config={"effort": "medium"}).bind_tools(tools)


class Session:
    """One question on its way through the graph. It can stop for a person and go on later.

    `pending` is what waits for a yes or a no (the tool and its arguments), or None.
    `record` is the finished answer with everything that happened, or None while it runs.
    A terminal asks at once (`answer`, below). A web page keeps the Session, shows the request,
    and calls `resume` when somebody clicks: the graph saved its state, so nothing is redone.
    What the model cost so far is written to the cost log each time the run stops, so a
    question that nobody comes back to is still counted. Call `close` on a Session you give up.
    """

    def __init__(self, question: str, *, setup: str = "skill", model: str = common.DEFAULT_MODEL, llm=None,
                 bridge: Bridge | None = None, approval: str = "never", show=None, write_cost: bool = True) -> None:
        self.question, self.pending, self.record = question, None, None
        self._write_cost = write_cost
        self._own_bridge = bridge is None
        self.bridge = bridge or Bridge(setup)
        self.meter = common.Meter(model=model, agent="langgraph")
        try:
            tools = [{"name": tool.name, "description": tool.description, "input_schema": tool.input_schema}
                     for tool in self.bridge.tools]
            if setup == "skill":
                tools += common.SKILL_TOOLS
            system = common.system_prompt(setup, self.bridge.instructions, self.bridge.dictionary)
            self._graph = build_graph(llm or make_llm(model, tools), self.bridge, system, self.meter,
                                      approval=approval, show=show)
            self._thread = {"configurable": {"thread_id": str(uuid.uuid4())}, "recursion_limit": 60}
            self._advance({"messages": [HumanMessage(content=question)], "rounds": 0, "refused": [], "reminded": False})
        except BaseException:
            self.close()
            raise

    def _advance(self, what) -> None:
        state = self._graph.invoke(what, self._thread)
        waiting = state.get("__interrupt__")                   # the graph is waiting for a person
        self.pending = waiting[0].value if waiting else None
        if self.pending is None:
            self.record = self.meter.close(self.question, text_of(state["messages"][-1]), write=self._write_cost)
            self.close()
        elif self._write_cost:
            self.meter.log()

    def resume(self, verdict: str) -> None:
        """Give the person's answer ('yes' or anything else) and let the graph go on."""
        try:
            self._advance(Command(resume=verdict))
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        if self._write_cost:
            self.meter.log()                 # nothing new to write when the answer was finished
        if self._own_bridge:
            self._own_bridge = False
            self.bridge.close()


def answer(question: str, *, setup: str = "skill", model: str = common.DEFAULT_MODEL, llm=None,
           bridge: Bridge | None = None, approval: str = "never", decide=None, show=None,
           write_cost: bool = True) -> dict:
    """Answer one question with the graph. `decide` is called when a person must approve a
    query (it receives the tool and its arguments and returns 'yes' or 'no')."""
    session = Session(question, setup=setup, model=model, llm=llm, bridge=bridge, approval=approval,
                      show=show, write_cost=write_cost)
    try:
        while session.pending:
            session.resume((decide or (lambda request: "yes"))(session.pending))
        return session.record
    finally:
        session.close()


def ask_person(request: dict) -> str:
    print(f"\n  The agent wants to run free SQL:\n    {request['arguments'].get('sql', request['arguments'])}")
    return input("  Allow it? (yes/no) ").strip() or "no"


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Ask the LangGraph agent one question.")
    parser.add_argument("question")
    parser.add_argument("--setup", choices=common.SETUPS, default="skill")
    parser.add_argument("--model", default=common.DEFAULT_MODEL)
    parser.add_argument("--approval", choices=("never", "ask"), default="never",
                        help="'ask' pauses before free SQL and waits for your yes or no")
    arguments = parser.parse_args()
    common.load_env()
    try:
        record = answer(arguments.question, setup=arguments.setup, model=arguments.model,
                        approval=arguments.approval, decide=ask_person, show=print)
    except common.BudgetReached as stop:
        sys.exit(str(stop))
    print("\n" + record["answer"])
    print(f"\n[{record['model_calls']} model calls, {len(record['tool_calls'])} tool calls, "
          f"{record['seconds']} s, {record['usd']:.4f} USD, {common.spent():.2f} USD spent in all]")


if __name__ == "__main__":
    main()
