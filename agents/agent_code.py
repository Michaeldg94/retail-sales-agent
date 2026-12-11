"""Agent 3 of 4: a CODE agent (smolagents). For the comparison.

    python -m agents.agent_code "Compare net sales of Q3 2011 with Q3 2010, in per cent."

The two agents before this one act by TOOL CALLS: the model writes the name of one tool and
its arguments, the program runs it, the model reads the result, and so on, one step at a time.

A code agent acts by writing a short PYTHON PROGRAM. The tools are functions it may call
inside that program. So it can call two tools, keep both results in variables, and compute
the difference itself, all in one step.

    tool calls:   model -> "sales_summary(Q3 2011)" -> result -> model -> "sales_summary(Q3 2010)"
                  -> result -> model does the arithmetic in its head -> answer
    code agent:   model -> a = sales_summary(Q3 2011); b = sales_summary(Q3 2010)
                           final_answer((a - b) / b)            -> answer

What it gains: fewer rounds, and arithmetic done by Python instead of by the model.
What it costs: the program was written by a model, and you are running it. So here it runs in
smolagents' restricted interpreter (no file access, no imports beyond `json` and `math`), and
this agent is NOT given the free SQL tool. At a client it would run in a locked-down container.
"""

from __future__ import annotations

import json
import sys

from . import common
from .mcp_bridge import Bridge

JSON_TYPES = {"string": "string", "integer": "integer", "number": "number", "boolean": "boolean"}
NOT_FOR_CODE = {"run_select"}


def make_tools(bridge: Bridge, meter: common.Meter, with_skill: bool, show):
    """Turn each MCP tool into a function the generated program may call."""
    from smolagents import Tool

    def build(name: str, description: str, schema: dict, run):
        required = set(schema.get("required", []))
        inputs = {key: {"type": JSON_TYPES.get(spec.get("type", "string"), "any"),
                        "description": spec.get("description") or spec.get("title") or key,
                        **({} if key in required else {"nullable": True})}
                  for key, spec in schema.get("properties", {}).items()}

        class McpTool(Tool):
            skip_forward_signature_validation = True

            def forward(self, **arguments):
                arguments = {key: value for key, value in arguments.items() if value is not None}
                text, is_error = run(arguments)
                meter.tool(name, arguments, text, is_error)
                show(f"  {name}({json.dumps(arguments, ensure_ascii=False)})" + ("  -> ERROR" if is_error else ""))
                if is_error:
                    raise ValueError(text)          # the program stops, the model reads why
                try:
                    return json.loads(text)         # a dictionary the program can read by key
                except json.JSONDecodeError:
                    return text

        McpTool.name, McpTool.description, McpTool.inputs, McpTool.output_type = name, description, inputs, "object"
        return McpTool()

    tools = [build(tool.name, tool.description, tool.input_schema,
                   lambda arguments, tool=tool: bridge.call(tool.name, arguments))
             for tool in bridge.tools if tool.name not in NOT_FOR_CODE]
    if with_skill:
        tools += [build(spec["name"], spec["description"], spec["input_schema"],
                        lambda arguments, spec=spec: common.run_skill_tool(spec["name"], arguments))
                  for spec in common.SKILL_TOOLS]
    return tools


def make_model(model: str):
    """Claude through LiteLLM, the door smolagents uses for models that are not on Hugging Face."""
    from smolagents import LiteLLMModel
    return LiteLLMModel(model_id=f"anthropic/{model}", max_tokens=8000)


def answer(question: str, *, setup: str = "skill", model: str = common.DEFAULT_MODEL, llm=None,
           bridge: Bridge | None = None, show=None, write_cost: bool = True) -> dict:
    from smolagents import CodeAgent
    from smolagents.monitoring import LogLevel

    show = show or (lambda line: None)
    own_bridge = bridge is None
    bridge = bridge or Bridge(setup)
    meter = common.Meter(model=model, agent="code")
    try:
        common.check_budget()
        agent = CodeAgent(
            tools=make_tools(bridge, meter, setup == "skill", show),
            model=llm or make_model(model),
            instructions=common.system_prompt(setup, bridge.instructions, bridge.dictionary),
            additional_authorized_imports=["json", "math"],
            max_steps=common.MAX_TURNS,
            verbosity_level=LogLevel.OFF,
        )
        result = agent.run(question, return_full_result=True)
        usage = result.token_usage
        if usage is not None:                       # smolagents reports totals, without cache detail
            meter.input_tokens, meter.output_tokens = usage.input_tokens, usage.output_tokens
        meter.model_calls = sum(1 for step in result.steps if step.get("model_output") is not None
                                or step.get("model_output_message") is not None) or len(result.steps)
        record = meter.close(question, str(result.output), write=write_cost)
        record["programs"] = [step.get("code_action") for step in result.steps if step.get("code_action")]
        return record
    finally:
        if own_bridge:
            bridge.close()


def main() -> None:
    import argparse
    parser = argparse.ArgumentParser(description="Ask the code agent one question.")
    parser.add_argument("question")
    parser.add_argument("--setup", choices=common.SETUPS, default="skill")
    parser.add_argument("--model", default=common.DEFAULT_MODEL)
    arguments = parser.parse_args()
    common.load_env()
    try:
        record = answer(arguments.question, setup=arguments.setup, model=arguments.model, show=print)
    except common.BudgetReached as stop:
        sys.exit(str(stop))
    for number, program in enumerate(record["programs"], 1):
        print(f"\n--- program {number}, written by the model ---\n{program}")
    print("\n" + record["answer"])
    print(f"\n[{record['model_calls']} model calls, {len(record['tool_calls'])} tool calls, "
          f"{record['seconds']} s, {record['usd']:.4f} USD, {common.spent():.2f} USD spent in all]")


if __name__ == "__main__":
    main()
