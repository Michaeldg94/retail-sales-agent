"""Agent 1 of 4: the loop written out by hand. READ THIS FILE FIRST.

    python -m agents.agent_by_hand "How much did we sell in November 2011?"

An agent is four things, and all four are in the function `answer` below:

    1. a MODEL      a language model that can ask for a tool instead of answering
    2. TOOLS        here, the eight tools of the MCP server (and two that read the Skill)
    3. a LOOP       ask the model, run the tools it asked for, give it the results, ask again
    4. a STOP       the model answers in plain text, or ten rounds have passed

No framework is used: only Anthropic's own Python package to call the model, and the bridge
to reach the MCP server. The three other agents do the same job with a framework each.
"""

from __future__ import annotations

import json
import sys

import anthropic

from . import common
from .mcp_bridge import Bridge


def answer(question: str, *, setup: str = "skill", model: str = common.DEFAULT_MODEL,
           client=None, bridge: Bridge | None = None, show=None, write_cost: bool = True) -> dict:
    """Answer one question. Returns the answer with everything that happened on the way.

    `setup` chooses how much the model is given: 'tools', 'dictionary' or 'skill'.
    `show` is an optional function called with one line of text per step (the demo prints it).
    """
    show = show or (lambda line: None)
    client = client or anthropic.Anthropic()          # reads ANTHROPIC_API_KEY from the environment
    own_bridge = bridge is None
    bridge = bridge or Bridge(setup)
    meter = common.Meter(model=model, agent="by_hand")
    try:
        # TOOLS: what the server offers, in the shape the model expects. With the Skill
        # set-up, two more tools let the model read the Skill when it decides it needs it.
        tools = [{"name": tool.name, "description": tool.description, "input_schema": tool.input_schema}
                 for tool in bridge.tools]
        if setup == "skill":
            tools += common.SKILL_TOOLS
        system = common.system_prompt(setup, bridge.instructions, bridge.dictionary)
        messages = [{"role": "user", "content": question}]
        final = "Stopped: ten rounds passed without a final answer."

        for turn in range(1, common.MAX_TURNS + 1):                      # the LOOP
            common.check_budget()                                         # never past the money limit
            response = client.beta.messages.create(                       # the MODEL
                model=model, max_tokens=16000, system=system, tools=tools, messages=messages,
                output_config={"effort": "medium"},
                cache_control={"type": "ephemeral"},   # repeated rounds re-read the start at a tenth of the price
                **common.fallback_arguments(model),
            )
            usage = response.usage
            meter.add(usage.input_tokens, usage.output_tokens,
                      getattr(usage, "cache_read_input_tokens", 0), getattr(usage, "cache_creation_input_tokens", 0))

            if response.stop_reason == "refusal":
                final = "The model declined to answer this request."
                break
            # Whatever the model sent is put back in the conversation unchanged.
            messages.append({"role": "assistant", "content": response.content})
            requests = [block for block in response.content if block.type == "tool_use"]

            if response.stop_reason != "tool_use" or not requests:        # the STOP: plain text
                final = "".join(block.text for block in response.content if block.type == "text").strip()
                if response.stop_reason == "max_tokens":
                    final += "\n[The answer was cut: it reached the length limit.]"
                break

            results = []
            for request in requests:                                      # run every tool it asked for
                if request.name in ("load_skill", "read_skill_file"):
                    text, is_error = common.run_skill_tool(request.name, request.input)
                else:
                    text, is_error = bridge.call(request.name, request.input)
                meter.tool(request.name, request.input, text, is_error)
                show(f"  round {turn}: {request.name}({json.dumps(request.input, ensure_ascii=False)})"
                     + ("  -> ERROR" if is_error else ""))
                results.append({"type": "tool_result", "tool_use_id": request.id, "content": text, "is_error": is_error})
            messages.append({"role": "user", "content": results})        # all results in ONE message

        return meter.close(question, final, write=write_cost)
    finally:
        if write_cost:
            meter.log()                     # a run that failed half-way has still cost money
        if own_bridge:
            bridge.close()


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Ask the hand-written agent one question.")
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
