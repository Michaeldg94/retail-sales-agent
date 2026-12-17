# What I checked myself

This list is mine. Claude Code wrote the code of this project. Each line below is something I did with my own hands, with the date and the command. A line is written only after I did it.

| Date | What I checked | How |
|----|----|----|
| 16 Dec 2026 | I can draw the flow from the raw file to an answer, with its five numbers, in English and Spanish | on paper, from memory, 90 seconds |
| 16 Dec 2026 | The 22,523 lines exported twice are really there: 1,088 invoices appear in both sheets, with 22,523 lines in each | two queries I ran on `raw` (below) |
| 17 Dec 2026 | A full rebuild is safe to run again | `.venv/bin/python -m retail.pipeline --twice`: four tables, identical |
| 17 Dec 2026 | The gate refuses a bad build | I broke a rule in `src/retail/build.py`, ran the pipeline, read which check failed, restored the rule |
| 17 Dec 2026 | A check of my own, the 23rd, and the proof that it can fail | added to `src/retail/checks.py`: every line set aside for no price really has no price. With the rule at < 1, it failed on 204,499 rows.  |
| 17 Dec 2026 | The write hidden in a `WITH` clause: seen, tested, closed | the attack line I added to `tests/test_server.py` failed, then `BEGIN TRANSACTION READ ONLY`, then all tests passed |
| 16 Dec 2026 | Two cancelled orders are more than half of the 2011 returns: 53.3% | queries I ran on `sales` (below) |

## My queries

``` sql
SELECT "Invoice" FROM raw GROUP BY "Invoice" HAVING count(DISTINCT source_sheet) = 2
```

Result: 1,088 invoices.

``` sql
SELECT source_sheet, count(*) FROM raw
WHERE "Invoice" IN (SELECT "Invoice" FROM raw GROUP BY "Invoice" HAVING count(DISTINCT source_sheet) = 2)
GROUP BY source_sheet
```

Result: 22,523 lines in "Year 2009-2010" and 22,523 lines in "Year 2010-2011".

``` sql
SELECT invoice, min(invoice_ts) AS entered, sum(amount) AS total FROM sales
WHERE is_return AND kind = 'product' AND year(invoice_date) = 2011
GROUP BY invoice ORDER BY total LIMIT 2
```

Result: C581484 (9 Dec 2011, 09:27, -168,469.60) cancels order 581483, entered at 09:15 by the same customer. C541433 (18 Jan 2011, 10:17, -77,183.60) cancels order 541431, entered at 10:01 by the same customer. Together, 53.3% of all 2011 returns (461,116.32).

## What I changed

One line for each commit of mine. My commits are the ones with no co-author line: `git log` shows them.

| Date | Commit | What it is |
|---|---|---|
| 17 Dec 2026 | `f8fad93` | My checks: the flow, the 22,523 lines exported twice, the two cancelled orders |
| 17 Dec 2026 | `835d770` | I closed the write hidden in a `WITH` clause: the attack test first, then a read-only transaction |
| 17 Dec 2026 | `c01f2f6` | The README says 50 tests, with my attack test |
| 17 Dec 2026 | `587736b` | My 23rd check: every line set aside for no price really has no price, and the proof it can fail |
