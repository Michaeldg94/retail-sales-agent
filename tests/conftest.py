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
# No test may spend money. One of the libraries loads the project's .env file when it is imported
# (found by an independent AI review on 17 December 2026). A variable that is already set is not
# replaced, so the real key never enters this process: a stand-in forgotten by a test fails, it does not pay.
os.environ["ANTHROPIC_API_KEY"] = "not-a-key"


@pytest.fixture(scope="session")
def expected() -> dict:
    """The answers counted apart in pandas from the raw file (evals/oracle.py)."""
    return json.loads((ROOT / "evals" / "expected.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def bridge():
    from agents.mcp_bridge import Bridge
    with Bridge("skill", log=ROOT / "runs" / "calls_tests.jsonl") as connection:
        yield connection
