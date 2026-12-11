# A sales assistant for a retailer's commercial team

An AI agent that answers a sales team's questions ("how much did we sell in November?",
"which products come back most?") from governed data, built in the order it would be built for
a client: the data first, then a safe door to it, then a written method, then the agent, and a
test set that says how often it is right and what a right answer costs.

**How it was built.** Claude Code, an AI coding assistant, wrote the code in December 2026. I
chose the field, ran it, and checked the results. What I verified with my own hands, and when,
is in [`MY_CHECKS.md`](MY_CHECKS.md). The rules the assistant worked under are in
[`CLAUDE.md`](CLAUDE.md).

## The picture

```
 public sales file      build           four clean tables       MCP server            agent               answer
 (1,067,371 lines) ---> 5 decisions --> sales_lines, products, --> 8 tools,       --> by hand         --> a figure, its period,
                        22 checks       customers, dates           read-only,         LangGraph  (*)      the orders it rests on
                        THE GATE        + a data dictionary        every call         code agent          measured on 20
                                                                   logged             LlamaIndex          questions
                                                                       ^
                                                                the Skill: how a careful
                                                                analyst uses those tools
```

(*) the main one. The three others exist for the comparison.

| Layer | Where | In one sentence |
|---|---|---|
| Data | `src/retail/ingest.py`, `build.py`, `checks.py`, `pipeline.py` | The raw file is kept as served, five written decisions turn it into four tables, 22 checks run on them, and a gate lets nothing read a build that failed |
| Description | `data_dictionary.yaml` | What one row is, the definitions, the traps, and what the data cannot answer |
| Access | `src/retail/server.py`, `db.py` | An MCP server: tools named after the questions people ask, and one open query tool behind four walls |
| Method | `.claude/skills/retail-sales-analyst/` | A Skill: the procedure, the definitions, the shape of an answer, what to refuse |
| Agent | `agents/` | The same job four ways, on the same server and the same Skill |
| Measurement | `evals/` | Twenty questions whose answers pandas counted separately, a score, and the cost |

## Run it

```
uv sync --group agents --group dev          # once: installs everything into .venv
.venv/bin/python -m retail.pipeline         # download (45 MB, once), build, 22 checks, the gate
.venv/bin/python -m retail.pipeline --twice # build twice and compare the tables
.venv/bin/python -m pytest -q               # 45 tests, no model, no cost
cp .env.example .env                        # then put your Anthropic API key in .env
.venv/bin/python -m agents.agent_langgraph "What were our net sales in 2011?"
.venv/bin/python evals/run.py --estimate    # what a test run would cost, before you start one
.venv/bin/python demo.py --replay reference # a saved session: no key and no network needed
```

To read the code, start with `src/retail/build.py` (the five decisions at its top), then
`src/retail/server.py` (`run_select` and its four walls), then `agents/agent_by_hand.py`.

## Design decisions

1. **Data first.** An agent repeats whatever the table holds. The source file exports the
   invoices of 1 to 9 December 2010 twice (22,523 lines): left in, those sales would be counted
   twice, and the agent would say it with confidence. A test proves that the two copies are
   identical, line for line, before one is set aside. Every line set aside keeps its reason
   (`data/gold/rejected_lines.parquet`).
2. **A gate, not a hope.** `python -m retail.pipeline` writes the verdict of the 22 checks and a
   fingerprint of each table. The server refuses to start on a build that failed, on an empty
   table, or on a table file that changed after it was checked.
3. **Tools follow questions, not tables.** `sales_summary`, `top_products`, `sales_by_country`:
   seven named tools cover what a sales team asks every week. One open query tool covers the
   rest.
4. **The open query tool sits behind four walls.** The database's own parser must see exactly
   one statement of type SELECT. It runs in a transaction that is always rolled back. At most
   61 rows are fetched. It is stopped after ten seconds. Under them, the connection can reach
   no file and no network, and its copy of the data has no customer number at all.
   **The first version had one wall, and it had a hole:** it looked at the first word, so
   `WITH k AS (SELECT 1) DELETE FROM sales_lines` went through. An independent review found it.
   Eleven attack tests now cover it (`tests/test_server.py`).
5. **Errors are sentences the model can act on.** "by must be one of: month, quarter,
   weekday. You sent 'day'." A model can then correct itself on the next call.
6. **The Skill is the method, the server is the access.** The Skill says that "sales" means net
   sales, that December 2011 holds nine days, and what to refuse. It is read in three steps:
   two lines always, the instructions when a question matches, a reference file when needed.
7. **One agent to present, three to compare.** Because the tools sit behind MCP and the method
   sits in a Skill, the agent itself is thin: about a hundred lines by hand. The same server
   and Skill run under LangGraph, a code agent (smolagents) and LlamaIndex without a change.
8. **A person can approve an open query.** Started with `--approval ask`, the LangGraph agent
   stops before `run_select`, saves its state and waits for a yes. The test runs do not pause.
9. **Measured, with the bill.** Expected answers come from pandas on the raw file, by other
   code than the server's. The table reports right answers, tool calls, seconds and cents per
   right answer, per agent, per set-up and per model.

## What the data is, and is not

"Online Retail II", UCI Machine Learning Repository, licence CC BY 4.0
(https://archive.ics.uci.edu/dataset/502/online+retail+ii). One UK online retailer of gifts,
1 December 2009 to 9 December 2011, amounts in pounds. It is real and it is old: one company,
fifteen years ago, with no cost and no margin. It stands in for a client's sales data. The data
folders are not in this repository: the pipeline downloads the file.

## Results

Runs of 11 December 2026: twenty questions, one fresh run for each, 15 runs, 5.59 US dollars
in all. `python evals/run.py --report` prints this table from the saved answers.

| Agent | Given | Model | Right | Tool calls | Seconds | USD | Cents per right answer | Missed |
|---|---|---|---|---|---|---|---|---|
| by_hand | skill | claude-haiku-5-5 | 20 of 20 | 39 | 74 | 0.013 | 0.06 | none |
| by_hand | skill | claude-opus-5-5 | 20 of 20 | 47 | 111 | 0.457 | 2.28 | none |
| langgraph | tools | claude-haiku-5-5 | 20 of 20 | 35 | 56 | 0.007 | 0.04 | none |
| langgraph | tools | claude-sonnet-5-5 | 20 of 20 | 38 | 62 | 0.115 | 0.58 | none |
| langgraph | tools | claude-opus-5-5 | 20 of 20 | 48 | 110 | 0.336 | 1.68 | none |
| langgraph | dictionary | claude-haiku-5-5 | 20 of 20 | 24 | 57 | 0.008 | 0.04 | none |
| langgraph | dictionary | claude-sonnet-5-5 | 19 of 20 | 24 | 64 | 0.101 | 0.53 | best_month |
| langgraph | dictionary | claude-opus-5-5 | 20 of 20 | 26 | 100 | 0.288 | 1.44 | none |
| langgraph | skill | claude-haiku-5-5 | 20 of 20 | 42 | 77 | 0.013 | 0.07 | none |
| langgraph | skill | claude-sonnet-5-5 | 20 of 20 | 45 | 84 | 0.222 | 1.11 | none |
| langgraph | skill | claude-opus-5-5 | 20 of 20 | 47 | 112 | 0.471 | 2.36 | none |
| code | skill | claude-haiku-5-5 | 19 of 20 | 44 | 238 | 0.097 | 0.51 | lines_per_order_2011 |
| code | skill | claude-opus-5-5 | 19 of 20 | 47 | 155 | 2.042 | 10.75 | lines_per_order_2011 |
| llamaindex | skill | claude-haiku-5-5 | 20 of 20 | 35 | 122 | 0.026 | 0.13 | none |
| llamaindex | skill | claude-opus-5-5 | 20 of 20 | 48 | 168 | 1.201 | 6.01 | none |

What the table says:

1. **The smallest model was enough.** The LangGraph agent with the Skill got 20 of 20 on
   Haiku 5.5 and on Opus 5.5. One right answer cost 0.07 cents on the small model and 2.4 cents
   on the large one: 35 times more, for the same score.
2. **The framework changed the cost, not the score.** By hand, LangGraph and LlamaIndex: 20 of
   20. The code agent: 19, and the dearest run of all.
3. **The code agent's miss is the price of a safety decision.** It is not given the open
   query tool. Asked how many lines an order holds, it said that it could not answer.
4. **The test set was too easy to show what the dictionary and the Skill add.** The tools alone
   already got 20 of 20 on every model, because each result carries its period, its orders and a
   mark on an incomplete month. The Skill added 40 to 90 per cent to the cost of an answer and no
   right answer. What it changes is the shape and wording of the answers, which this score does
   not measure. A harder set, written with the people who ask the questions, is the next step.
5. **Read the misses before you believe a score.** Of four first misses, one was the scorer's
   (a refusal worded in a way it did not know: corrected in `evals/questions.yaml`), two were the
   code agent rightly saying it could not answer, and one was a right answer with the month
   written in French ("Novembre 2011"), which stays a miss.

## Limits, said plainly

- **It is a full rebuild, not a nightly load.** The build rewrites the four tables from the raw
  file each time. That is why it is safe to run again. Adding tonight's file to yesterday's
  tables (new lines, a file sent twice, a line that arrives late) is not built.
- **Two of the 22 checks describe this one file**: its period, and its 25 months. The gate
  would refuse next month's file until they are changed. That is deliberate for a fixed file
  and wrong for a live one.
- **The scorer checks that the right figure is in the answer.** A right figure beside a wrong
  one still passes, unless the question says which must come first. So the score says "the
  right number was found", not "nothing wrong was said".
- Twenty questions are a test set, not a proof, and nearly every run got them all: they were
  easy. `evals/questions_hard.yaml` is a second set written to need the Skill's rules.
- One run per question. The same question can take another path on another run.
- Three of the four agents are tested with a scripted model in `tests/` (the loop, the tools,
  the pause, the stop). The LlamaIndex agent is not.
- What a client would still need: logins, so that each tool runs with the rights of the person
  who asks; a scheduled load with an alert when the gate closes; someone watching the call log
  and the cost; and a test set written with the people who will ask the questions.

## Licence

MIT. The data has its own licence (CC BY 4.0), see above.
