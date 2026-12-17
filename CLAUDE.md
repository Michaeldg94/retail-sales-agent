# Rules for an AI coding assistant working in this repository

This project was written by an AI coding assistant (Claude Code) for a person who answers for
it. These are the rules it was built under. They hold for any assistant that works here next.

## Before you claim that anything works

```
.venv/bin/ruff check .
.venv/bin/python -m retail.pipeline      # the 23 checks and the gate
.venv/bin/python -m pytest -q
```

All three must pass. Say what you ran and what it printed. "It should work" is not a result.

## What you may never do

- **Never edit a test, a check or an expected answer to make it pass.** If one fails, the code
  or the claim is wrong. `evals/expected.json` is written only by `evals/oracle.py`, which
  counts from the raw file with its own code.
- **Never type a number into a document.** Every figure comes from a file that a command
  produced: the build, the checks, the saved answers in `runs/`.
- **Never widen what the open query tool accepts** (`run_select` in `src/retail/server.py`)
  without a new attack test that fails first.
- **Never read, print or commit `.env`.** Never run anything that calls a paid model without
  being asked, and say the expected cost first. The cost log is `runs/cost.jsonl`.

## How to say who did what

- What the assistant wrote, found or fixed is said to be the assistant's.
- `MY_CHECKS.md` belongs to the person. Do not write in it.
- A sentence that says a person verified something needs a line in `MY_CHECKS.md` behind it.

## Where things are

- `src/retail/`: ingest, build, checks, pipeline (the gate), db (sealed connections), server (MCP).
- `agents/`: the same agent four ways. `mcp_bridge.py` is the one door to the server.
- `app.py`: the LangGraph agent as a page (Streamlit). `agents/approval.py` is what a person is
  shown before an open query runs. `agents/charts.py` draws a chart from a tool's rows, by fixed
  rules. `tests/test_app.py` drives the page without a browser.
- `evals/`: the questions, the oracle, the scorer, the runner. `runs/`: every saved answer.
- `.claude/skills/retail-sales-analyst/`: the Skill. `tests/test_skill.py` keeps it true.
