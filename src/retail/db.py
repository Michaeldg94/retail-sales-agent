"""Two sealed connections: one for the named tools, one for open queries.

The tables are copied into memory, then the connection is sealed: it can read no file, write
no temporary file, reach no network and change no setting, whatever SQL it is given. Nothing is connected to the files
on disk any more, so no statement can change THEM. The copy in memory is another matter: a
sealed connection can still be written to. So the open query tool has its own walls on top
(server.py, run_select): one SELECT only, and a transaction that is always rolled back.

Why two. The named tools need the customer number to count customers, and they only ever
return groups. The free SQL tool can ask anything, so its copy of the data has no customer
number at all. That rule is not a sentence in a prompt: the column is simply not there.
"""

from __future__ import annotations

import hashlib
import json

import duckdb

from . import paths
from .paths import CUSTOMERS, DATES, PRODUCTS, SALES

OPEN_COLUMNS = ("invoice, invoice_date, invoice_ts, stock_code, quantity, unit_price, amount, "
                "country, kind, is_return, repeats_a_line")


def _seal(con: duckdb.DuckDBPyConnection) -> duckdb.DuckDBPyConnection:
    con.execute("SET memory_limit = '2GB'")              # the database stops at 2 GB of its own memory
    con.execute("SET max_temp_directory_size = '0B'")    # and may not spill to the disk when it runs out
    con.execute("SET enable_external_access = false")    # no file of the disk, no network
    con.execute("SET lock_configuration = true")         # and none of this can be switched back
    return con


class BuildNotVerified(RuntimeError):
    """The tables may not be read: no build passed the gate, or the files changed since it did."""


def require_verified_build() -> dict:
    """The gate, seen from the reader's side. Called before any table is loaded."""
    if not paths.BUILD_FILE.exists():
        raise BuildNotVerified("No verified build. Run: python -m retail.pipeline")
    record = json.loads(paths.BUILD_FILE.read_text(encoding="utf-8"))
    if not record.get("passed"):
        raise BuildNotVerified("The last build did not pass its checks: " + "; ".join(record.get("reasons", []))
                               + ". Fix the build and run: python -m retail.pipeline")
    for name, path in paths.TABLES.items():
        if not path.exists() or hashlib.sha256(path.read_bytes()).hexdigest() != record["files"].get(name):
            raise BuildNotVerified(f"The table {name} changed after it was checked. Run: python -m retail.pipeline")
    return record


def connect_full() -> duckdb.DuckDBPyConnection:
    """Every table and every column. For the named tools only."""
    require_verified_build()
    con = duckdb.connect(":memory:")
    con.execute("CREATE TABLE sales_lines AS SELECT * FROM read_parquet(?)", [str(SALES)])
    con.execute("CREATE TABLE products AS SELECT * FROM read_parquet(?)", [str(PRODUCTS)])
    con.execute("CREATE TABLE customers AS SELECT * FROM read_parquet(?)", [str(CUSTOMERS)])
    con.execute("CREATE TABLE dates AS SELECT * FROM read_parquet(?)", [str(DATES)])
    return _seal(con)


def connect_open() -> duckdb.DuckDBPyConnection:
    """What an open query may see: the sales without the customer number, the products, the dates."""
    require_verified_build()
    con = duckdb.connect(":memory:")
    con.execute(f"CREATE TABLE sales_lines AS SELECT {OPEN_COLUMNS} FROM read_parquet(?)", [str(SALES)])
    con.execute("CREATE TABLE products AS SELECT * FROM read_parquet(?)", [str(PRODUCTS)])
    con.execute("CREATE TABLE dates AS SELECT * FROM read_parquet(?)", [str(DATES)])
    return _seal(con)
