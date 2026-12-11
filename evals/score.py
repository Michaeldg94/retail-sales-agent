"""Score one answer against the known values. No model judges a model here: only numbers and words.

Where this scorer is weak, said plainly: it checks that the right figure IS in the answer. An
answer that gives the right figure beside a wrong one still passes, unless the question uses
the `before` rule. So a score from this file says "the right number was found", not "nothing
wrong was said". Reading the misses, and a sample of the hits, stays a person's job.
"""

from __future__ import annotations

import re

# A number as people write it: 9,032,384.97 or 9032384.97, with an optional "million" or "k".
# The separators accepted inside a number are the comma, the space and the narrow no-break space.
NUMBER = re.compile(
    r"(?<![\w.])(-?\d{1,3}(?:[,  ]\d{3})+(?:\.\d+)?|-?\d+(?:\.\d+)?)\s*(million|mn|m\b|thousand|k\b)?",
    re.IGNORECASE)
SEPARATORS = re.compile(r"[,  ]")
SCALE = {"million": 1e6, "mn": 1e6, "m": 1e6, "thousand": 1e3, "k": 1e3}


def numbers_at(text: str) -> list[tuple[float, int]]:
    """Every number of an answer with the place where it stands: 9,032,384.97 and 9.03 million both count."""
    found = []
    for match in NUMBER.finditer(text):
        digits, scale = match.group(1), match.group(2)
        try:
            value = float(SEPARATORS.sub("", digits))
        except ValueError:
            continue
        found.append((value, match.start()))
        if scale:
            found.append((value * SCALE[scale.lower()], match.start()))
    return found


def numbers_in(text: str) -> list[float]:
    return [value for value, _ in numbers_at(text)]


def first_place(want: float, text: str, tolerance: float) -> int | None:
    """Where a wanted figure first stands in the answer, or None if it is not there."""
    margin = max(abs(want) * tolerance, 0.011)
    places = [place for value, place in numbers_at(text) if abs(value - want) <= margin]
    return min(places) if places else None


def lookup(expected: dict, path: str):
    node = expected
    for part in path.split("."):
        node = node[part]
    return node


def is_correct(question: dict, answer: str, expected: dict) -> tuple[bool, str]:
    text = answer or ""
    low = text.lower()
    if "refuse" in question:
        said = any(phrase.lower() in low for phrase in question["refuse"])
        return said, "said that the data cannot answer" if said else "did not say that the data cannot answer"
    tolerance = question.get("tol", 0.005)
    found = numbers_in(text)
    wanted = [float(lookup(expected, path)) for path in question.get("expect", [])] + [float(v) for v in question.get("value", [])]
    for want in wanted:
        margin = max(abs(want) * tolerance, 0.011 if isinstance(tolerance, float) and tolerance else 0.0)
        if not any(abs(value - want) <= margin or abs(abs(value) - abs(want)) <= margin for value in found):
            return False, f"{want:g} is not in the answer"
    words = question.get("any", [])
    if words and not any(word.lower() in low for word in words):
        return False, f"none of {words[:3]} is in the answer"
    # before: [[A, B]] means figure A must be in the answer, and stand before figure B if B is there too.
    for first, second in question.get("before", []):
        a = float(lookup(expected, first)) if isinstance(first, str) else float(first)
        b = float(lookup(expected, second)) if isinstance(second, str) else float(second)
        place_a, place_b = first_place(a, text, tolerance), first_place(b, text, tolerance)
        if place_a is None:
            return False, f"{a:g} is not in the answer"
        if place_b is not None and place_b < place_a:
            return False, f"{b:g} comes before {a:g}"
    return True, "every expected value is in the answer"
