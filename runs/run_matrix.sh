#!/usr/bin/env bash
# The comparison of 11 December 2026: one line per run. Each run is 20 questions.
cd "$(dirname "$0")/.."
run() { echo "=== $*"; .venv/bin/python evals/run.py "$@" 2>&1 | grep -E "^(ok|MISS|Stopped|No API|langgraph|by_hand|code|llamaindex)" | grep -E "MISS|Stopped|No API" ; }
run --agent langgraph --setup tools --model claude-haiku-5-5
run --agent langgraph --setup dictionary --model claude-haiku-5-5
for setup in tools dictionary skill; do run --agent langgraph --setup $setup --model claude-sonnet-5-5; done
for agent in by_hand code llamaindex; do run --agent $agent --setup skill --model claude-haiku-5-5; done
for setup in tools dictionary skill; do run --agent langgraph --setup $setup --model claude-opus-5-5; done
for agent in by_hand code llamaindex; do run --agent $agent --setup skill --model claude-opus-5-5; done
echo "=== DONE"; .venv/bin/python evals/run.py --report 2>&1 | grep -v -i warn
