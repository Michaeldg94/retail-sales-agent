"""Agent 4 of 4: the same job in LlamaIndex. Kept small, for the comparison.

    python -m agents.agent_llamaindex "Which countries bought most in 2010?"

LlamaIndex's real strength is DOCUMENTS: reading files, cutting them into passages, finding
the passages that answer a question, and handing them to a model (this is called retrieval,
or RAG). This project has no documents: its knowledge is numbers in tables, and a number is
computed, not searched for. So here LlamaIndex only shows two things:

  * the same server and the same Skill work under a third framework, unchanged
  * LlamaIndex's OWN connector to MCP (`llama-index-tools-mcp`) already speaks the server's
    version of the protocol, so this agent does not need the bridge for its tool calls

If the retailer added its product guidelines or its returns policy as PDF files, this is the
framework where that part would be built, as one more tool beside the others.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys

from . import common
from .mcp_bridge import ROOT, Bridge


def _usage(raw) -> dict:
    """Token counts from one model reply, whatever shape LlamaIndex hands back."""
    usage = raw.get("usage") if isinstance(raw, dict) else getattr(raw, "usage", None)
    if usage is None:
        return {}
    read = (lambda key: usage.get(key, 0) if isinstance(usage, dict) else getattr(usage, key, 0))
    return {"input_tokens": read("input_tokens") or 0, "output_tokens": read("output_tokens") or 0,
            "cache_read": read("cache_read_input_tokens") or 0, "cache_write": read("cache_creation_input_tokens") or 0}


async def _answer(question: str, setup: str, model: str, llm, meter: common.Meter, show) -> str:
    from llama_index.core.agent.workflow import AgentOutput, FunctionAgent, ToolCallResult
    from llama_index.core.tools import FunctionTool
    from llama_index.tools.mcp import BasicMCPClient, McpToolSpec

    # The instructions and the data dictionary come from the server, read once through the bridge.
    with Bridge(setup) as bridge:
        system = common.system_prompt(setup, bridge.instructions, bridge.dictionary)

    environment = {**os.environ, "RETAIL_LOG": str(ROOT / "runs" / "calls.jsonl")}
    if setup == "tools":
        environment["RETAIL_PLAIN"] = "1"
    client = BasicMCPClient(sys.executable, args=["-m", "retail.server"], env=environment)
    tools = await McpToolSpec(client=client).to_tool_list_async()       # LlamaIndex's own connector
    if setup == "skill":
        def load_skill(name: str) -> str:
            """Read the full instructions of a Skill listed in your instructions."""
            return common.run_skill_tool("load_skill", {"name": name})[0]

        def read_skill_file(path: str) -> str:
            """Read one reference file of the loaded Skill, by the path its instructions give."""
            return common.run_skill_tool("read_skill_file", {"path": path})[0]

        tools += [FunctionTool.from_defaults(fn=load_skill), FunctionTool.from_defaults(fn=read_skill_file)]

    if llm is None:
        from llama_index.llms.anthropic import Anthropic
        llm = Anthropic(model=model, max_tokens=16000)
    agent = FunctionAgent(tools=tools, llm=llm, system_prompt=system)
    handler = agent.run(user_msg=question, max_iterations=common.MAX_TURNS)
    async for event in handler.stream_events():
        if isinstance(event, AgentOutput):                               # one reply of the model
            meter.add(**_usage(event.raw))
        elif isinstance(event, ToolCallResult):                          # one tool that ran
            output = event.tool_output
            text = str(getattr(output, "content", output))
            failed = bool(getattr(output, "is_error", False)) or text.startswith("Error executing tool")
            meter.tool(event.tool_name, event.tool_kwargs, text, failed)
            show(f"  {event.tool_name}({json.dumps(event.tool_kwargs, ensure_ascii=False, default=str)})"
                 + ("  -> ERROR" if failed else ""))
    return str(await handler)


def answer(question: str, *, setup: str = "skill", model: str = common.DEFAULT_MODEL, llm=None,
           show=None, write_cost: bool = True) -> dict:
    common.check_budget()
    meter = common.Meter(model=model, agent="llamaindex")
    try:
        text = asyncio.run(_answer(question, setup, model, llm, meter, show or (lambda line: None)))
        return meter.close(question, text.strip(), write=write_cost)
    finally:
        if write_cost:
            meter.log()                     # a run that failed half-way has still cost money


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Ask the LlamaIndex agent one question.")
    parser.add_argument("question")
    parser.add_argument("--setup", choices=common.SETUPS, default="skill")
    parser.add_argument("--model", default=common.DEFAULT_MODEL)
    arguments = parser.parse_args()
    common.load_env()
    try:
        record = answer(arguments.question, setup=arguments.setup, model=arguments.model, show=print)
    except common.BudgetReached as stop:
        sys.exit(str(stop))
    print("\n" + record["answer"])
    print(f"\n[{record['model_calls']} model calls, {len(record['tool_calls'])} tool calls, "
          f"{record['seconds']} s, {record['usd']:.4f} USD, {common.spent():.2f} USD spent in all]")


if __name__ == "__main__":
    main()
