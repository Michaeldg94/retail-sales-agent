"""Run the test set through an agent, score it, and count what it cost.

    python evals/run.py --estimate                              # what a run would cost, nothing is sent
    python evals/run.py --agent langgraph                       # 20 questions, the Skill set-up, the default model
    python evals/run.py --agent langgraph --setup tools         # the tools alone: no dictionary, no Skill
    python evals/run.py --agent by_hand --model claude-haiku-5-5
    python evals/run.py --agent code --only q3_change net_2011  # two questions only
    python evals/run.py --agent langgraph --resume              # go on after a stop
    python evals/run.py --report                                # the table, from the saved runs
    python evals/run.py --rescore                               # score the saved answers again

Three things are compared, one at a time, on the same twenty questions:
  the AGENT   by_hand, langgraph, code, llamaindex        (does the framework matter?)
  the SET-UP  tools, dictionary, skill                    (what does each piece of description add?)
  the MODEL   claude-haiku-5-5, claude-sonnet-5-5, claude-opus-5-5   (which model is enough?)

Every answer is written to disk at once (runs/answers_<agent>_<setup>_<model>.jsonl), with
its tool calls and its cost. The run stops by itself at the money limit (RETAIL_BUDGET_USD,
30 US dollars unless you change it).
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import warnings
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
warnings.filterwarnings("ignore")

from score import is_correct

from agents import common

RUNS = ROOT / "runs"
AGENTS = ("by_hand", "langgraph", "code", "llamaindex")
# A rough size of one answer, for --estimate only: tokens read and written over its rounds.
TYPICAL = {"input_tokens": 14000, "output_tokens": 1500}


def load_agent(name: str):
    module = {"by_hand": "agents.agent_by_hand", "langgraph": "agents.agent_langgraph",
              "code": "agents.agent_code", "llamaindex": "agents.agent_llamaindex"}[name]
    return __import__(module, fromlist=["answer"]).answer


def target(agent: str, setup: str, model: str, which: str = "first", run: int = 1) -> Path:
    stem = f"answers_{agent}_{setup}_{model}" if which == "first" else f"hard_{agent}_{setup}_{model}_run{run}"
    return RUNS / f"{stem}.jsonl"


def save(path: Path, record: dict) -> None:
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
        handle.flush()
        os.fsync(handle.fileno())


def read(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.exists() else []


def report() -> None:
    paths = sorted(RUNS.glob("answers_*.jsonl")) + sorted(RUNS.glob("hard_*.jsonl"))
    if not paths:
        print("No saved run yet.")
        return
    print(f"{'agent':11} {'set-up':11} {'model':18} {'right':>8} {'tools':>6} {'sec':>6} {'USD':>7} {'USD per right':>14}   misses")
    for path in paths:
        records = read(path)
        if not records or path.stem.count(".") > 0:
            continue
        first = records[0]
        right = sum(record["correct"] for record in records)
        usd = sum(record.get("usd", 0) for record in records)
        tools = sum(len(record.get("tool_calls", [])) for record in records)
        seconds = sum(record.get("seconds", 0) for record in records)
        per_right = f"{usd / right:.4f}" if right else "-"
        misses = ", ".join(record["id"] for record in records if not record["correct"]) or "none"
        print(f"{first['agent']:11} {first['setup']:11} {first['model']:18} {right:>3} of {len(records):<2} {tools:>6} "
              f"{seconds:>6.0f} {usd:>7.3f} {per_right:>14}   {misses}")
    print(f"\nSpent in all, by the cost log: {common.spent():.2f} USD (limit {common.BUDGET_USD:.2f}).")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--agent", choices=AGENTS)
    parser.add_argument("--setup", choices=common.SETUPS, default="skill")
    parser.add_argument("--model", default=common.DEFAULT_MODEL)
    parser.add_argument("--only", nargs="*")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--report", action="store_true")
    parser.add_argument("--rescore", action="store_true")
    parser.add_argument("--estimate", action="store_true")
    parser.add_argument("--set", dest="which", choices=("first", "hard"), default="first",
                        help="'hard' runs evals/questions_hard.yaml, the set written to need the Skill")
    parser.add_argument("--run", type=int, default=1, help="with --set hard: the number of this run (1, 2, 3)")
    arguments = parser.parse_args()
    common.load_env()                       # before any figure is printed: the money limit may be set in .env
    source = "questions.yaml" if arguments.which == "first" else "questions_hard.yaml"
    questions = yaml.safe_load((ROOT / "evals" / source).read_text(encoding="utf-8"))["questions"]
    questions = [question for question in questions if "TODO" not in question["question"]]
    expected = json.loads((ROOT / "evals" / "expected.json").read_text(encoding="utf-8"))

    if arguments.estimate:
        print(f"One run is {len(questions)} questions. A rough cost per run, by model:")
        for model in common.PRICES:
            one = common.cost_usd(model, TYPICAL["input_tokens"], TYPICAL["output_tokens"])
            print(f"  {model:18} about {one * len(questions):6.2f} USD  ({one:.4f} a question)")
        print(f"Spent so far: {common.spent():.2f} USD. The limit is {common.BUDGET_USD:.2f} USD.")
        return 0
    if arguments.rescore:
        by_id = {question["id"]: question for question in questions}
        hard = yaml.safe_load((ROOT / "evals" / "questions_hard.yaml").read_text(encoding="utf-8"))["questions"]
        by_id.update({question["id"]: question for question in hard})
        for path in sorted(RUNS.glob("answers_*.jsonl")) + sorted(RUNS.glob("hard_*.jsonl")):
            records = read(path)
            for record in records:
                if record["id"] in by_id:
                    record["correct"], record["why"] = is_correct(by_id[record["id"]], record["answer"], expected)
            path.write_text("".join(json.dumps(record, ensure_ascii=False, default=str) + "\n" for record in records), encoding="utf-8")
    if arguments.report or arguments.rescore or not arguments.agent:
        report()
        return 0

    common.load_env()
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")):
        print("No API key found. Put ANTHROPIC_API_KEY=... in the file .env of this project.")
        return 1
    if arguments.model not in common.PRICES:
        print(f"No price on file for {arguments.model}: add it to agents/prices.yaml first.")
        return 1
    answer = load_agent(arguments.agent)
    path = target(arguments.agent, arguments.setup, arguments.model, arguments.which, arguments.run)
    RUNS.mkdir(exist_ok=True)
    done = {record["id"] for record in read(path)} if arguments.resume else set()
    if not arguments.resume and not arguments.only and path.exists():
        path.rename(path.with_suffix(f".{time.strftime('%Y%m%d_%H%M%S')}.jsonl"))
    for question in questions:
        if question["id"] in done or (arguments.only and question["id"] not in arguments.only):
            continue
        try:
            record = answer(question["question"], setup=arguments.setup, model=arguments.model)
        except common.BudgetReached as stop:
            print(stop)
            break
        except Exception as error:  # noqa: BLE001  one failed question must not lose the run
            record = {"answer": "", "error": f"{type(error).__name__}: {error}"[:400], "usd": 0, "seconds": 0, "tool_calls": []}
        correct, why = is_correct(question, record["answer"], expected)
        save(path, {"id": question["id"], "agent": arguments.agent, "setup": arguments.setup, "model": arguments.model,
                    "correct": correct, "why": why, **record})
        print(f"{'ok  ' if correct else 'MISS'} {question['id']}: {why} "
              f"({record.get('seconds', 0)} s, {record.get('usd', 0):.4f} USD)" + (f"  [{record['error']}]" if record.get("error") else ""))
    report()
    return 0


if __name__ == "__main__":
    sys.exit(main())
