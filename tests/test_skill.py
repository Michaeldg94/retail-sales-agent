"""The Skill is text, and text can rot. These tests keep it true."""

import json
import re

import yaml
from score import numbers_in

from agents import common

SKILL = common.SKILL_DIR


def test_the_format_follows_the_agent_skills_specification():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    front = yaml.safe_load(text.split("---")[1])
    assert front["name"] == SKILL.name and re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", front["name"])
    assert 50 < len(front["description"]) <= 1024 and "Use when" in front["description"]
    assert len(text.splitlines()) < 500


def test_every_link_of_the_skill_resolves():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    links = re.findall(r"\]\(((?:references|scripts)/[^)]+)\)", text)
    assert len(links) >= 3 and all((SKILL / link).is_file() for link in links)


def test_every_tool_the_skill_names_exists(bridge):
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    named = set(re.findall(r"`([a-z_]+)`", text.split("| The question is about | Tool |")[1].split("## The shape")[0]))
    assert named <= {tool.name for tool in bridge.tools}, named


def test_every_sql_pattern_runs(bridge):
    patterns = re.findall(r"```sql\n(.*?)```", (SKILL / "references" / "sql_patterns.md").read_text(encoding="utf-8"), re.DOTALL)
    assert len(patterns) == 5
    for sql in patterns:
        text, is_error = bridge.call("run_select", {"sql": sql})
        assert not is_error and json.loads(text)["row_count"] >= 1, (sql, text)


def test_every_figure_in_the_examples_is_the_real_one(bridge, expected):
    text = (SKILL / "references" / "examples.md").read_text(encoding="utf-8")
    december = json.loads(bridge.call("sales_summary", {"start": "2011-12-01", "end": "2011-12-09"})[0])
    countries = json.loads(bridge.call("sales_by_country", {"start": "2011-01-01", "end": "2011-12-09", "limit": 2})[0])["rows"]
    real = [expected["y2011"]["net"], expected["y2011"]["orders"], expected["y2011"]["gross"], expected["y2011"]["returns"],
            expected["second_country_2011"]["net"], countries[1]["orders"], countries[1]["identified_customers"],
            december["net_sales"], december["orders"], december["returns"], 80995]
    found = numbers_in(text)
    assert all(any(abs(value - want) < 0.006 for value in found) for want in real)
    assert "4.9 per cent" in text and round(expected["y2011"]["return_rate_pct"], 1) == 4.9
    assert "3.0 per cent" in text and round(expected["second_country_2011"]["share_pct"], 1) == 3.0


def test_the_skill_is_read_in_three_steps():
    card = common.skill_card()
    assert set(card) == {"name", "description"}                      # step 1: two lines, always
    assert "## Procedure" in common.skill_body()                     # step 2: the body, on demand
    assert "Net sales" in common.skill_file("references/definitions.md")   # step 3: a file, on demand
    _, is_error = common.run_skill_tool("read_skill_file", {"path": "../../../.env"})
    assert is_error                                                  # and nothing outside the folder
