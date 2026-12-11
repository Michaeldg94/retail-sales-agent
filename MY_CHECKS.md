# What I checked myself

This list is mine. Claude Code wrote the code of this project. Each line below is something I
did with my own hands, with the date and the command. A line is written only after I did it.

| Date | What I checked | How |
|---|---|---|
| | The 22,523 lines exported twice are really there, and really identical | my own query on `data/bronze/invoice_lines_raw.parquet` (below) |
| | A full rebuild is safe to run again | `.venv/bin/python -m retail.pipeline --twice`: four tables, identical |
| | The gate refuses a bad build | I broke a rule in `src/retail/build.py`, ran the pipeline, read which check failed, restored the rule |
| | A check of my own, the 23rd, and the proof that it can fail | added to `src/retail/checks.py`: |
| | The write hidden in a `WITH` clause: seen, tested, closed | the attack line I added to `tests/test_server.py` failed, then `BEGIN TRANSACTION READ ONLY`, then all tests passed |
| | Two cancelled orders are more than half of the 2011 returns | my own query on `sales` (below) |
| | Four test questions of my own | written in `evals/questions_hard.yaml`, each answer counted with my own SQL (below) |

## My queries

Paste here the queries you wrote yourself, with the figure each one returned.

## What I changed

One line for each commit of mine.
