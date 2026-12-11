"""The whole pipeline in one command, with a gate at the end.

    python -m retail.pipeline            # ingest (if needed), build, check, and write the verdict
    python -m retail.pipeline --twice    # build twice and compare: is a full rebuild safe to run again?

The gate. The last step writes `data/gold/_build.json`: when the build ran, how many rows each
table holds, the result of every check, and a fingerprint of each table file. The server reads
that file before it loads anything (db.py). If the file is missing, if a check failed, if a
table is empty, or if a table file changed after it was checked, the server refuses to start.
So a build that "succeeded" with wrong or empty tables cannot be read by anybody, person or
agent.

What "safe to run again" means here: the build reads the raw file and rewrites all four
tables from zero, so running it twice gives the same tables. `--twice` proves it by comparing
the content of the tables after each run. It is a full rebuild. It is not an incremental load:
this project never adds tonight's file to yesterday's tables.
"""

from __future__ import annotations

import hashlib
import json
import sys
import time

import pandas as pd

from . import build, checks, ingest
from .paths import BUILD_FILE, TABLES


def file_fingerprint(path) -> str:
    """A fingerprint of a file's bytes: it changes if one byte changes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def content_fingerprints() -> dict[str, str]:
    """A fingerprint of each table's CONTENT, row by row, whatever the bytes of its file."""
    return {name: hex(int(pd.util.hash_pandas_object(pd.read_parquet(path), index=False).sum()) & (2**64 - 1))
            for name, path in TABLES.items()}


def verdict(row_counts: dict[str, int], results: list[tuple[str, int]]) -> tuple[bool, list[str]]:
    """Does this build pass the gate? Returns yes or no, and every reason for a no."""
    reasons = [f"the table {name} is empty" for name, rows in row_counts.items() if rows == 0]
    reasons += [f"check failed: {name} ({broken:,} rows)" for name, broken in results if broken]
    return not reasons, reasons


def run(with_ingest: bool = True) -> dict:
    """Run the steps and write the verdict. Returns what was written."""
    if with_ingest:
        ingest.download()
        ingest.to_bronze()
    counts = build.build()
    results = checks.run()
    row_counts = {name: len(pd.read_parquet(path, columns=[pd.read_parquet(path).columns[0]])) for name, path in TABLES.items()}
    passed, reasons = verdict(row_counts, results)
    record = {
        "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "passed": passed,
        "reasons": reasons,
        "build_counts": counts,
        "row_counts": row_counts,
        "checks": [{"check": name, "rows_breaking_it": broken} for name, broken in results],
        "files": {name: file_fingerprint(path) for name, path in TABLES.items()},
    }
    BUILD_FILE.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    return record


def main() -> int:
    if "--twice" in sys.argv:
        run()
        first = content_fingerprints()
        record = run(with_ingest=False)
        second = content_fingerprints()
        for name in TABLES:
            print(f"{name:12} first build {first[name]}   second build {second[name]}   "
                  f"{'identical' if first[name] == second[name] else 'DIFFERENT'}")
        same = first == second
        print("\nA full rebuild is safe to run again: the two builds gave identical tables." if same
              else "\nThe two builds differ: a rebuild is NOT safe to run again.")
        return 0 if same and record["passed"] else 1
    record = run()
    for item in record["checks"]:
        print(f"{'ok  ' if item['rows_breaking_it'] == 0 else 'FAIL'}  {item['check']}")
    print(f"\n{sum(1 for item in record['checks'] if item['rows_breaking_it'] == 0)} of {len(record['checks'])} checks pass. "
          + ("The gate is open: the server may read these tables." if record["passed"]
             else "THE GATE IS CLOSED: " + "; ".join(record["reasons"])))
    return 0 if record["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
