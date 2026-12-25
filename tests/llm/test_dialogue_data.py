"""Checks for the committed, held-out text dialogue datasets."""

import json
import operator
import re
from pathlib import Path

from tools.llm.generate_dialogue_data import SPLITS, generate

ROOT = Path(__file__).resolve().parents[2]


def load_data():
    return {
        split: [
            json.loads(line)
            for line in (ROOT / "assets" / "llm" / f"{split}.jsonl").read_text().splitlines()
        ]
        for split in SPLITS
    }


def normalize(value):
    return " ".join(value.casefold().split())


def test_generator_is_deterministic():
    assert generate() == generate()


def test_records_have_valid_schema_and_printable_text():
    for records in load_data().values():
        assert records
        for record in records:
            assert {"prompt", "response", "category", "family"} <= record.keys()
            assert all(
                isinstance(record[key], str) and record[key].strip()
                for key in ("prompt", "response", "category", "family")
            )
            assert 1 <= len(record["prompt"]) <= 35
            assert all(32 <= ord(c) <= 126 for c in record["prompt"])
            assert 1 <= len(record["response"]) <= 16
            assert all(32 <= ord(c) <= 126 for c in record["response"])


def test_prompts_and_expression_families_are_disjoint():
    data = load_data()
    for split, records in data.items():
        responses = {}
        for row in records:
            prompt = normalize(row["prompt"])
            assert prompt not in responses or responses[prompt] == row["response"], (split, prompt)
            responses[prompt] = row["response"]
    for i, left in enumerate(SPLITS):
        for right in SPLITS[i + 1 :]:
            for field in ("prompt", "family"):
                left_values = {normalize(row[field]) for row in data[left]}
                right_values = {normalize(row[field]) for row in data[right]}
                assert left_values.isdisjoint(right_values), (left, right, field)


def test_arithmetic_answers():
    ops = {
        "+": operator.add,
        "-": operator.sub,
        "*": operator.mul,
        "plus": operator.add,
        "minus": operator.sub,
        "times": operator.mul,
    }
    for records in load_data().values():
        for row in records:
            if row["category"] == "arithmetic":
                # Check familiar expressions without restricting manually added
                # arithmetic prompts to the generator's current phrasing.
                match = re.fullmatch(
                    r"(?:what is|calculate|how much is)\s+(-?\d+)\s+"
                    r"(\+|-|\*|plus|minus|times)\s+(-?\d+)\s*[?.!]?(?:\s*)",
                    row["prompt"],
                    flags=re.IGNORECASE,
                )
                if not match:
                    continue
                a, op, b = match.groups()
                assert row["response"] == str(ops[op.lower()](int(a), int(b)))


def test_required_list_files_command():
    records = load_data()["train"]
    answers = {row["prompt"]: row["response"] for row in records}
    assert answers["list files"] == "ls"
