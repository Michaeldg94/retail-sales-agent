"""What every agent of this project shares: the model's name, the money, the Skill, the rules.

Nothing here is an agent. It is the part that must be the same for all four, so that a
comparison between them compares the agents and nothing else.
"""

from __future__ import annotations

import json
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
RUNS = ROOT / "runs"
SKILL_DIR = ROOT / ".claude" / "skills" / "retail-sales-analyst"
COST_LOG = RUNS / "cost.jsonl"

DEFAULT_MODEL = os.environ.get("RETAIL_MODEL", "claude-opus-5-5")
BUDGET_USD = float(os.environ.get("RETAIL_BUDGET_USD", "30"))
MAX_TURNS = 10          # the stop: an agent that has not answered after ten rounds is stopped
SETUPS = ("tools", "dictionary", "skill")
PRICES = yaml.safe_load((Path(__file__).parent / "prices.yaml").read_text(encoding="utf-8"))

BASE_RULES = (
    "You answer questions about a retailer's sales for its commercial team. Use the tools: "
    "never answer a figure from memory. If the data cannot answer, say so in one sentence and "
    "give what it can say on the same subject. Be brief."
)


class BudgetReached(RuntimeError):
    """Raised before a model call when the money spent so far has reached the limit."""


def load_env() -> None:
    """Read ANTHROPIC_API_KEY from the project's .env file, if there is one. Never printed.

    The money limit is read again afterwards: this module is imported before the file is loaded,
    so a RETAIL_BUDGET_USD written in .env would otherwise be ignored.
    """
    global BUDGET_USD
    try:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
    except ImportError:
        pass
    BUDGET_USD = float(os.environ.get("RETAIL_BUDGET_USD", "30"))


# --- money -------------------------------------------------------------------------------

def cost_usd(model: str, input_tokens: int, output_tokens: int, cache_read: int = 0, cache_write: int = 0) -> float:
    """What one answer cost. `input_tokens` are the tokens that were NOT read from the cache."""
    price = PRICES[model]
    return (input_tokens * price["input"] + output_tokens * price["output"]
            + cache_read * price["cache_read"] + cache_write * price["cache_write"]) / 1_000_000


def spent() -> float:
    """Dollars spent by this project so far, from the cost log."""
    if not COST_LOG.exists():
        return 0.0
    return sum(json.loads(line)["usd"] for line in COST_LOG.read_text(encoding="utf-8").splitlines() if line.strip())


def check_budget() -> None:
    if spent() >= BUDGET_USD:
        raise BudgetReached(f"Stopped: {spent():.2f} USD spent, the limit is {BUDGET_USD:.2f} USD "
                            "(RETAIL_BUDGET_USD). Nothing more is sent to the model.")


@dataclass
class Meter:
    """Counts what one answer used. Every agent fills one, the same way."""
    model: str
    agent: str
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read: int = 0
    cache_write: int = 0
    model_calls: int = 0
    tool_calls: list = field(default_factory=list)
    started: float = field(default_factory=time.time)
    logged: list = field(default_factory=lambda: [0, 0, 0, 0])     # the tokens already in the cost log

    def add(self, input_tokens: int = 0, output_tokens: int = 0, cache_read: int = 0, cache_write: int = 0) -> None:
        self.input_tokens += int(input_tokens or 0)
        self.output_tokens += int(output_tokens or 0)
        self.cache_read += int(cache_read or 0)
        self.cache_write += int(cache_write or 0)
        self.model_calls += 1

    def tool(self, name: str, arguments: dict, result: str, is_error: bool = False) -> None:
        self.tool_calls.append({"tool": name, "arguments": arguments, "result": result[:2000], "error": is_error})

    @property
    def usd(self) -> float:
        return cost_usd(self.model, self.input_tokens, self.output_tokens, self.cache_read, self.cache_write)

    def close(self, question: str, answer: str, write: bool = True) -> dict:
        """The record of one answer. Written to the cost log at once, so a stop loses nothing."""
        record = {
            "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "agent": self.agent, "model": self.model,
            "question": question, "answer": answer, "seconds": round(time.time() - self.started, 1),
            "model_calls": self.model_calls, "tool_calls": self.tool_calls,
            "input_tokens": self.input_tokens, "output_tokens": self.output_tokens,
            "cache_read": self.cache_read, "cache_write": self.cache_write, "usd": round(self.usd, 6),
        }
        if write:
            self.log()
        return record

    def log(self) -> None:
        """Write to the cost log what was used since the last time this was called.

        It is called when an answer ends. It is also called when a run stops to wait for a
        person, and when a run is given up: money already spent must count against the limit
        even if nobody comes back. The lines of one answer add up to its cost.
        """
        now = [self.input_tokens, self.output_tokens, self.cache_read, self.cache_write]
        new = [after - before for after, before in zip(now, self.logged, strict=True)]
        if not any(new):
            return
        self.logged = now
        RUNS.mkdir(parents=True, exist_ok=True)
        with COST_LOG.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "agent": self.agent, "model": self.model,
                                     "usd": round(cost_usd(self.model, *new), 6),
                                     "input_tokens": new[0], "output_tokens": new[1]}) + "\n")


# --- the Skill, loaded the way the Agent Skills format intends ---------------------------

def skill_card() -> dict:
    """The two lines an assistant always sees: the Skill's name and its description."""
    text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    front = yaml.safe_load(text.split("---")[1])
    return {"name": front["name"], "description": front["description"]}


def skill_body() -> str:
    """The instructions, read only when a question matches the description."""
    return (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8").split("---", 2)[2].strip()


def skill_file(path: str) -> str:
    """One reference file of the Skill, read only when the instructions send the assistant there."""
    target = (SKILL_DIR / path).resolve()
    if SKILL_DIR.resolve() not in target.parents or not target.is_file():
        available = sorted(str(p.relative_to(SKILL_DIR)) for p in (SKILL_DIR / "references").glob("*.md"))
        raise FileNotFoundError(f"No such file in the Skill: {path}. Available: {', '.join(available)}")
    return target.read_text(encoding="utf-8")


SKILL_TOOLS = [
    {"name": "load_skill",
     "description": "Read the full instructions of a Skill listed in your instructions. Call it before you answer when the question matches the Skill's description.",
     "input_schema": {"type": "object", "properties": {"name": {"type": "string"}}, "required": ["name"]}},
    {"name": "read_skill_file",
     "description": "Read one reference file of the loaded Skill, by the path its instructions give (for example references/definitions.md).",
     "input_schema": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}},
]


def run_skill_tool(name: str, arguments: dict) -> tuple[str, bool]:
    """Answer load_skill and read_skill_file. Returns the text and whether it is an error."""
    try:
        if name == "load_skill":
            if arguments.get("name") != skill_card()["name"]:
                return f"No Skill named {arguments.get('name')!r}. Available: {skill_card()['name']}.", True
            return skill_body(), False
        return skill_file(str(arguments.get("path", ""))), False
    except FileNotFoundError as error:
        return str(error), True


def system_prompt(setup: str, server_instructions: str, dictionary: str | None) -> str:
    """What the model is told before the question. It grows with the set-up:
    tools (nearly nothing), dictionary (the description of the data), skill (plus the Skill's card)."""
    parts = [BASE_RULES, server_instructions or ""]
    if setup in ("dictionary", "skill") and dictionary:
        parts.append("The data dictionary:\n" + dictionary)
    if setup == "skill":
        card = skill_card()
        parts.append("Skills available (read one with load_skill before you answer, when the question "
                     f"matches its description):\n- {card['name']}: {card['description']}")
    return "\n\n".join(part for part in parts if part)


ANSWER_SHAPE = re.compile(r"\d")


def looks_complete(answer: str) -> bool:
    """A final answer must hold at least one figure, or say plainly that the data cannot answer."""
    lowered = answer.lower()
    return bool(ANSWER_SHAPE.search(answer)) or any(
        phrase in lowered for phrase in ("cannot", "can't", "not in the data", "does not hold", "no data"))


def fallback_arguments(model: str) -> dict:
    """Extra request fields for models that can decline a request for safety reasons.

    On Claude Opus 5.5 and Sonnet 5.5 a declined request simply stops unless a fallback is
    asked for. With these two fields the API re-runs it on another model inside the same call.
    Sales questions should never trigger it. It is here because it is the documented default.
    Set RETAIL_NO_FALLBACK=1 to send plain requests.
    """
    if os.environ.get("RETAIL_NO_FALLBACK") == "1" or model not in ("claude-opus-5-5", "claude-sonnet-5-5"):
        return {}
    return {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
