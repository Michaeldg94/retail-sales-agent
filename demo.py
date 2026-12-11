"""Show the agent at work, in a terminal: the question, each tool it calls, the answer, the cost.

    python demo.py                       # ask your own questions (needs the API key and the network)
    python demo.py --record monday       # the same, and save the session as runs/recorded_monday.jsonl
    python demo.py --replay monday       # play a saved session again: no key, no network, no cost
    python demo.py --replay              # list the saved sessions

In a meeting, show the replay. A live demonstration depends on a network you do not control.
The agent is the LangGraph one. Before the free SQL tool runs, it stops and asks you.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
RUNS = ROOT / "runs"


def show_record(record: dict, pause: float = 0.0) -> None:
    print(f"\nQ: {record['question']}")
    for call in record["tool_calls"]:
        time.sleep(pause)
        mark = "  (refused or failed)" if call["error"] else ""
        print(f"   tool: {call['tool']}({json.dumps(call['arguments'], ensure_ascii=False)}){mark}")
    time.sleep(pause)
    print(f"\nA: {record['answer']}")
    print(f"   [{record['model']}, {record['model_calls']} model calls, {len(record['tool_calls'])} tool calls, "
          f"{record['seconds']} s, {record['usd']:.4f} USD]")


def replay(name: str | None) -> int:
    saved = sorted(RUNS.glob("recorded_*.jsonl"))
    if not name:
        print("Saved sessions:", ", ".join(path.stem.removeprefix("recorded_") for path in saved) or "none yet")
        return 0
    path = RUNS / f"recorded_{name}.jsonl"
    if not path.exists():
        print(f"No saved session named {name}.")
        return 1
    for line in path.read_text(encoding="utf-8").splitlines():
        show_record(json.loads(line), pause=0.6)
    return 0


def live(record_as: str | None, model: str | None) -> int:
    from agents import agent_langgraph, common
    common.load_env()
    print("Ask about the retailer's sales (2009-12-01 to 2011-12-09). An empty line ends the session.")
    while True:
        try:
            question = input("\nQ: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if not question:
            break
        try:
            record = agent_langgraph.answer(question, model=model or common.DEFAULT_MODEL, approval="ask",
                                            decide=agent_langgraph.ask_person,
                                            show=lambda line: print("   tool:" + line.split(":", 1)[1]))
        except common.BudgetReached as stop:
            print(stop)
            break
        print(f"\nA: {record['answer']}")
        print(f"   [{record['model']}, {record['model_calls']} model calls, {len(record['tool_calls'])} tool calls, "
              f"{record['seconds']} s, {record['usd']:.4f} USD, {common.spent():.2f} USD spent in all]")
        if record_as:
            RUNS.mkdir(exist_ok=True)
            with (RUNS / f"recorded_{record_as}.jsonl").open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--replay", nargs="?", const="", help="play a saved session (no name: list them)")
    parser.add_argument("--record", help="save this session under a name")
    parser.add_argument("--model")
    arguments = parser.parse_args()
    sys.exit(replay(arguments.replay or None) if arguments.replay is not None else live(arguments.record, arguments.model))
