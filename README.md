# A sales assistant for a retailer's commercial team

An AI agent that answers a sales team's questions ("how much did we sell in November?",
"which products come back most?") from governed data, built in the order it would be built for
a client: the data first, then a safe door to it, then a written method, then the agent, and a
test set that says how often it is right and what a right answer costs.

**How it was built.** Claude Code, an AI coding assistant, wrote the code and most of this
README, and ran the measurements, in December 2026. Separate AI reviews, each started without the reasoning of the
one before, then looked for what was wrong: what they found is under "Design decisions" and
"Limits". What I verified with my own hands, and when, is in [`MY_CHECKS.md`](MY_CHECKS.md): a
line is written there only after I did it. The rules the assistant worked under are in
[`CLAUDE.md`](CLAUDE.md).

## The picture

```
 public sales file      build           four clean tables       MCP server            agent               answer
 (1,067,371 lines) ---> 5 decisions --> sales_lines, products, --> 8 tools,       --> by hand         --> a figure, its period,
                        23 checks       customers, dates           read-only,         LangGraph  (*)      the orders it rests on
                        THE GATE        + a data dictionary        every call         code agent          measured on 20
                                                                   logged             LlamaIndex          questions
                                                                       ^
                                                                the Skill: how a careful
                                                                analyst uses those tools
```

(*) the main one. The three others exist for the comparison.

| Layer | Where | In one sentence |
|---|---|---|
| Data | `src/retail/ingest.py`, `build.py`, `checks.py`, `pipeline.py` | The raw file is kept as served, five written decisions turn it into four tables, 23 checks run on them, and a gate lets nothing read a build that failed |
| Description | `data_dictionary.yaml` | What one row is, the definitions, the traps, and what the data cannot answer |
| Access | `src/retail/server.py`, `db.py` | An MCP server: tools named after the questions people ask, and one open query tool behind four walls |
| Method | `.claude/skills/retail-sales-analyst/` | A Skill: the procedure, the definitions, the shape of an answer, what to refuse |
| Agent | `agents/` | The same job four ways, on the same server and the same Skill |
| Measurement | `evals/` | Twenty questions whose answers pandas counted separately, a score, and the cost |

## Run it

It needs [uv](https://docs.astral.sh/uv/) and Python 3.12 (uv fetches it if it is missing).
The first install downloads about 1 GB of libraries.

```
# Free: no key, no model, no cost
uv sync --group agents --group dev --group gui   # once: installs everything into .venv
.venv/bin/python -m retail.pipeline         # download (45 MB, once), build, 23 checks, the gate
.venv/bin/python -m retail.pipeline --twice # build twice and compare the tables
.venv/bin/python -m pytest -q               # 87 tests, no model, no cost
.venv/bin/python demo.py --replay reference # a saved session: no key and no network needed
.venv/bin/python evals/run.py --estimate    # what a test run would cost, before you start one
.venv/bin/streamlit run app.py              # the page in the browser (below); its replay is free

# Paid: these call a model and need your own key
cp .env.example .env                        # then put your Anthropic API key in .env
.venv/bin/python -m agents.agent_langgraph "What were our net sales in 2011?"
```

`runs/cost.jsonl` is this project's own cost log, and it is in the repository as evidence: a
fresh copy starts with what was already spent here (5.60 US dollars), counted against the limit
of 30. Delete the file to start from zero, or set `RETAIL_BUDGET_USD` in `.env`.

To read the code, start with `src/retail/build.py` (the five decisions at its top), then
`src/retail/server.py` (`run_select` and its four walls), then `agents/agent_by_hand.py`.

## A page for people who do not use a terminal

![The page: an answer with a chart, a request for approval in plain words, an honest refusal](docs/page.png)

```
.venv/bin/streamlit run app.py              # then open http://localhost:8501
```

`app.py` puts the LangGraph agent behind a question box (Streamlit). It adds no power: the data
still comes only through the MCP server. Somebody still has to start the page from a terminal,
once; after that, the person who asks needs only the browser. Only this computer can open the
page (`.streamlit/config.toml`, and the page refuses to draw anywhere else). In live mode the
question and the tool results go to Anthropic's API, as they do from the terminal.

On the left, "Replay a saved session" plays a file of `runs/` with no key and no network:
`http://localhost:8501/?session=page` is the session of the picture. Claude Code recorded it on
17 December 2026 with a script that asked the three questions through the page and clicked
Approve, and the page says so on the card.

What the page changes is the approval. In the terminal the agent shows SQL and waits for a
yes, and a sales manager cannot judge SQL: the approval becomes a rubber stamp. The page shows
the request three ways (`agents/approval.py`):

- **In plain words**: one or two sentences written by the smallest model from the finished
  query (one more short call, logged in `runs/cost.jsonl` as `explainer`). A model wrote them,
  so they can be wrong, and the page says so.
- **What the query itself says**: the tables it reads and the columns it names, taken from the
  tree the database's parser makes of the query. No model is involved. The same tree shows a
  `DELETE` hidden in a `WITH` clause or a file given where a table goes, and the page marks
  both in red.
- **The SQL**, folded away, for those who read it.

Whatever is clicked, the walls of `run_select` hold. The approval is about whether the query
is the right one to run, not about protection.

**A chart, drawn from the tool's rows.** When a tool returns a series (sales month by month,
the top products, the countries, or an open query whose first column can label the bars), the
page draws it under the answer (`agents/charts.py`). No model chooses what is drawn or which
numbers go in: the rules are fixed, and the caption names the tool and the column. A month that
is not complete is said under the chart. One figure, two rows, a result cut short or weekdays
counted over a few days are not drawn. When a model tries a query, gives it up and writes
another, only the last one is drawn. The reason for all this is the limit written below: a
sentence can drift from the rows it was written from, and a chart made from those rows cannot.
In the picture, the model writes that activity "starts at 9:00", and the bars show about a
thousand orders in the hour before. An independent AI review read the chart's first version
and found five ways it could mislead or break: each is fixed, with a test.

**Who did what.** The question was mine: how would somebody with no Python and no SQL use
this, and what can they approve if they cannot read the query? Claude Code proposed this
answer and wrote the page, `agents/approval.py` and their tests, on 17 December 2026. Three
independent AI reviews then read it the same day, and a fourth read the fixes. They found
that a second click arriving late could approve a query nobody had read, that a step named
like a table hid that table from the facts (the fourth review: also when written in capital
letters), that a file given as a table was shown as a table, and that a name could carry
Markdown out of its box. Each is fixed, with a test. The chart came the same afternoon, after
another question of mine (can it draw figures?), and Claude Code wrote it too.

## Design decisions

1. **Data first.** An agent repeats whatever the table holds. The source file exports the
   invoices of 1 to 9 December 2010 twice (22,523 lines): left in, those sales would be counted
   twice, and the agent would say it with confidence. A test (`tests/test_data.py`) shows that
   in this file the two copies are identical, line for line. The build sets the first copy
   aside by invoice number and does not compare (see Limits). Every line set aside keeps its
   reason (`data/gold/rejected_lines.parquet`).
2. **A gate, not a hope.** `python -m retail.pipeline` writes the verdict of the 23 checks and a
   fingerprint of each table. The server refuses to start on a build that failed, on an empty
   table, or on a table file that changed after it was checked.
3. **Tools follow questions, not tables.** `sales_summary`, `top_products`, `sales_by_country`:
   seven named tools cover what a sales team asks every week. One open query tool covers the
   rest.
4. **The open query tool sits behind four walls.** The database's own parser must see exactly
   one statement of type SELECT. It runs in a read-only transaction that is always rolled back. The
   result is small: at most 60 rows come back, a cell that holds a list is refused, and so
   is a result of more than 100,000 characters. It is stopped after ten seconds. Under them,
   the connection can read no file, write no temporary file and reach no network, and its copy
   of the data has no customer number at all.
   **Two faults were found in it, both by AI reviews, on 11 December 2026.** In the first
   version the only guard against writing was a look at the first word, so
   `WITH k AS (SELECT 1) DELETE FROM sales_lines` went through. That one is closed, and attack
   tests cover it (`tests/test_server.py`). The second is a delete placed inside a `WITH` step
   that hands its rows to a SELECT (`WITH d AS (DELETE ... RETURNING *) SELECT ...`): the
   database calls the whole statement a SELECT. I closed it on 17 December 2026: the attack test
   first, then a read-only transaction.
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
   In the page (`app.py`) the same pause is a card with two buttons.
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

Runs of 11 December 2026: twenty questions, one fresh run for each, 15 runs. The cost log comes
to 5.59 US dollars: the fifteen runs, a few test calls and one recorded session. It is an
estimate from the token counts and the price list, not the bill. (The calls of 17 December,
through the terminal and the page, add under two cents.)
`python evals/run.py --report` prints the same figures from the saved answers, with the cost of
a right answer in dollars.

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

- **A right table does not make a right sentence.** On 17 December 2026, in a first session
  recorded through the page (`runs/recorded_first.jsonl`, by the same script), the smallest
  model wrote that six hours hold "about 70%" of the orders. The rows it had just read give 78
  per cent. The session of the picture has looser sentences of the same kind: "starts at 9:00"
  (995 orders in the hour before), "39,517 orders" where an order counted once gives 39,516
  (one invoice has lines on both sides of noon), and "very large orders cancelled on
  9 December" for what was one order. The agent's last step checks that an answer holds a
  figure, not that the figure is the one in the rows. The twenty test questions did not catch
  it: they score the figure asked for, not the sentences around it.
- **The page explains a query with a model, and has no login.** The sentence in plain words
  can be wrong or incomplete. The facts beside it are the parser's, but they name tables and
  columns, not meaning: a wrong filter or a wrong period would not show in them. And the page
  is a local tool for one person: nothing in it says who may ask what.
- **A group can hold one customer.** The named tools return groups, never a customer number.
  But in 2011 eight countries have a single identified customer, so a row of `sales_by_country`
  for one of them is one customer's year. A minimum group size is not built.
- **Most of the 23 checks test the build, not the source.** They prove that the tables keep
  their own rules: one row per key, signs, amounts, links between tables. They would not catch
  a wrong rule. No check compares the money that came in with the money kept and set aside,
  and none tests that a line set aside really meets its reason. The proof that the two exported
  copies are identical is a test, not a check, so a new file with a different overlap would
  pass the gate.
- **A cancellation counts as a return, and two cancellations weigh half.** Two very large
  orders of 2011 were each cancelled within minutes. Together they are 53.3 per cent of that
  year's returns (`tests/test_server.py` counts it). The return rate of 4.9 per cent is mostly
  those two corrections. The Skill warns about them. The test questions do not ask for the
  warning.
- **The expected answers share the build's definitions.** They are counted by other code, from
  the raw file, but the same assistant wrote both from the same rules. A wrong rule would pass
  both.
- **The gate catches an accident, not tampering.** It refuses a table that changed after it
  was checked. It would not stop someone who also rewrote the record beside the tables. And a
  failed build has already overwritten yesterday's good tables.
- **It is a full rebuild, not a nightly load.** The build rewrites the four tables from the raw
  file each time. That is why it is safe to run again. Adding tonight's file to yesterday's
  tables (new lines, a file sent twice, a line that arrives late) is not built.
- **Two of the 23 checks describe this one file**: its period, and its 25 months. The gate
  would refuse next month's file until they are changed. That is deliberate for a fixed file
  and wrong for a live one.
- **The scorer checks that the right figure is in the answer.** A right figure beside a wrong
  one still passes, unless the question says which must come first. So the score says "the
  right number was found", not "nothing wrong was said". On the December question it checks
  that the answer names the nine days, not whether it says that sales rose or fell. A refusal
  passes on a phrase, and the list of phrases was widened once after reading the answers.
- Twenty questions are a test set, not a proof, and nearly every run got them all: they were
  easy. `evals/questions_hard.yaml` is the start of a second set meant to need the Skill's rules: two
  example questions and four empty slots. It has not been run.
- One run per question. The same question can take another path on another run.
- "New customers" counts everyone of December 2009 as new, because the file starts that month.
- The memory limit bounds the database, not the Python process around it.
- Three of the four agents are tested with a scripted model in `tests/` (the loop, the tools,
  the pause, the stop). The LlamaIndex agent is not.
- What a client would still need: logins, so that each tool runs with the rights of the person
  who asks; a scheduled load with an alert when the gate closes; someone watching the call log
  and the cost; and a test set written with the people who will ask the questions.

## Licence

MIT. The data has its own licence (CC BY 4.0), see above.

