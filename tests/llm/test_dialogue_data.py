"""Checks for the generated, held-out dialogue datasets."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from src.llm.tools.build_dataset import SPLITS, validate_dataset

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "assets" / "llm"
CATEGORIES = {
    "dialogue",
    "graphics",
    "knowledge",
    "language",
    "limits",
    "reasoning",
    "shell",
    "systems",
    "typography",
}


@pytest.fixture(scope="module")
def datasets():
    return {
        split: [
            json.loads(line)
            for line in (DATA_DIR / f"{split}.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        for split in SPLITS
    }


def test_committed_data_matches_generator(tmp_path: Path):
    subprocess.run(
        [
            sys.executable,
            "-m",
            "src.llm.tools.build_dataset",
            "--output",
            str(tmp_path),
        ],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    for split in SPLITS:
        assert (tmp_path / f"{split}.jsonl").read_bytes() == (
            DATA_DIR / f"{split}.jsonl"
        ).read_bytes()


def test_dataset_constraints_and_coverage(datasets):
    # The validator checks schema, text limits, prompt and family isolation,
    # reasoning answers, and whether held-out responses occur in training.
    stats = validate_dataset(datasets)
    for split in SPLITS:
        assert set(stats[split]["categories"]) == CATEGORIES


@pytest.mark.parametrize(
    ("change", "error"),
    [
        ({"prompt": "x" * 36}, "length out of range"),
        ({"prompt": "LIST FILES"}, "Duplicate/leak prompt"),
        ({"family": "train family"}, "Family leak"),
        ({"response": "unseen answer"}, "responses unseen in train"),
        ({"prompt": "123 + 45", "response": "1", "category": "reasoning"}, "Arithmetic mismatch"),
    ],
)
def test_validator_rejects_invalid_data(change: dict[str, str], error: str):
    data = {
        "train": [
            {
                "prompt": "list files",
                "response": "ls",
                "category": "shell",
                "family": "train family",
            }
        ],
        "validation": [
            {
                "prompt": "show files",
                "response": "ls",
                "category": "shell",
                "family": "validation family",
            }
        ],
        "test": [
            {
                "prompt": "display files",
                "response": "ls",
                "category": "shell",
                "family": "test family",
            }
        ],
    }
    validate_dataset(data)
    data["test"][0].update(change)
    with pytest.raises(ValueError, match=error):
        validate_dataset(data)
