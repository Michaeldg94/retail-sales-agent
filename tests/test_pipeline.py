"""The gate: a build is read only if it passed, and a full rebuild is safe to run again."""

import json
import os
import shutil
import subprocess
import sys

import pytest

from retail import db, paths, pipeline


def test_an_empty_table_closes_the_gate():
    passed, reasons = pipeline.verdict({"sales_lines": 0, "products": 10}, [("some check", 0)])
    assert not passed and reasons == ["the table sales_lines is empty"]


def test_a_failed_check_closes_the_gate():
    passed, reasons = pipeline.verdict({"sales_lines": 5}, [("every price is above zero", 3)])
    assert not passed and "every price is above zero" in reasons[0]


def test_the_server_refuses_tables_that_no_build_verified(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "BUILD_FILE", tmp_path / "_build.json")
    with pytest.raises(db.BuildNotVerified, match="No verified build"):
        db.connect_open()


def test_the_server_refuses_a_build_that_failed(tmp_path, monkeypatch):
    record = json.loads(paths.BUILD_FILE.read_text(encoding="utf-8"))
    record.update(passed=False, reasons=["check failed: every price is above zero (3 rows)"])
    (tmp_path / "_build.json").write_text(json.dumps(record), encoding="utf-8")
    monkeypatch.setattr(paths, "BUILD_FILE", tmp_path / "_build.json")
    with pytest.raises(db.BuildNotVerified, match="every price is above zero"):
        db.connect_full()


def test_the_server_refuses_a_table_changed_after_it_was_checked(tmp_path, monkeypatch):
    record = json.loads(paths.BUILD_FILE.read_text(encoding="utf-8"))
    record["files"]["dates"] = "0" * 64                       # as if the file had been replaced
    (tmp_path / "_build.json").write_text(json.dumps(record), encoding="utf-8")
    monkeypatch.setattr(paths, "BUILD_FILE", tmp_path / "_build.json")
    with pytest.raises(db.BuildNotVerified, match="dates changed after it was checked"):
        db.connect_open()


def test_a_full_rebuild_gives_identical_tables(tmp_path):
    """Rebuilt from the same raw lines, the four tables come out identical.

    The rebuild runs in another process, with RETAIL_DATA pointing at a temporary folder, so
    running the tests never rewrites the tables that people read.
    """
    (tmp_path / "bronze").mkdir()
    shutil.copy(paths.LINES_RAW, tmp_path / "bronze" / paths.LINES_RAW.name)
    code = ("import json; from retail import pipeline; record = pipeline.run(with_ingest=False); "
            "print(json.dumps({'passed': record['passed'], 'prints': pipeline.content_fingerprints()}))")
    done = subprocess.run([sys.executable, "-c", code], env={**os.environ, "RETAIL_DATA": str(tmp_path)},
                          capture_output=True, text=True, check=True, cwd=paths.ROOT)
    rebuilt = json.loads(done.stdout.strip().splitlines()[-1])
    assert rebuilt["passed"] and rebuilt["prints"] == pipeline.content_fingerprints()
    assert (tmp_path / "gold" / "_build.json").exists()
