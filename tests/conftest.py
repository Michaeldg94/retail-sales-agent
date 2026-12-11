import json
import os
import sys
import warnings
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT / "evals"))
warnings.filterwarnings("ignore")
os.environ.setdefault("RETAIL_QUERY_SECONDS", "2")   # the server under test stops an open query after 2 s


@pytest.fixture(scope="session")
def expected() -> dict:
    """The answers counted apart in pandas from the raw file (evals/oracle.py)."""
    return json.loads((ROOT / "evals" / "expected.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def bridge():
    from agents.mcp_bridge import Bridge
    with Bridge("skill", log=ROOT / "runs" / "calls_tests.jsonl") as connection:
        yield connection
