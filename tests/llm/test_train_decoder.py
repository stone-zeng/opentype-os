"""Training and validation of the compact decoder on small synthetic samples."""

import json
import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import torch

from src.llm import tokenizer
from src.llm.compact import (
    DEC_HEADS,
    DEC_SOURCES,
    KEY_DIM,
    MAX_OUTPUT,
    READOUT_ROWS,
    CompactDecoder,
)
from src.llm.tools import train_decoder
from src.llm.tools.train_decoder import (
    evaluate_decoder,
    examples,
    prepare_evaluation,
    selection_key,
    training_weights,
)


class Encoder:
    def __init__(self, states: dict[str, int]) -> None:
        self.states = states
        self.calls = []

    def encode(self, prompt: str) -> list[int]:
        self.calls.append(prompt)
        return tokenizer.state_trits(self.states[prompt])


def row(prompt: str, response: str, category: str = "a", family: str = "family") -> dict[str, str]:
    return {"prompt": prompt, "response": response, "category": category, "family": family}


def test_free_gen_metrics_caching():
    rows = [
        row("a", "abc", "x"),
        row("a", "abc", "x"),
        row("b", "abd", "y"),
        row("c", "xy", "y"),
        row("d", "zzzzzz", "z"),
        row("e", "q", "z"),
    ]
    encoder = Encoder({"a": 0, "b": 0, "c": 1, "d": 2, "e": 3})
    prepared = prepare_evaluation(encoder, rows)
    assert encoder.calls == ["a", "b", "c", "d", "e"]

    class Decoder:
        def __init__(self) -> None:
            self.calls = []

        def generate(self, context: list[int]) -> str:
            state = tokenizer.state_id(context)
            self.calls.append(state)
            return ["abc", "x", "zzzzzz", ""][state]

    decoder = Decoder()
    result = evaluate_decoder(decoder, prepared)
    assert decoder.calls == [0, 1, 2, 3]
    assert result["count"] == 6
    assert result["exact_match"] == pytest.approx(3 / 6)
    assert result["first_character_accuracy"] == pytest.approx(5 / 6)
    assert result["category_macro_exact_match"] == pytest.approx((1 + 0 + 0.5) / 3)
    assert result["answer_macro_exact_match"] == pytest.approx(2 / 5)
    assert result["categories"]["x"]["correct"] == 2
    assert result["categories"]["y"]["count"] == 2
    assert result["zero_match_categories"] == ["y"]
    assert result["occupied_states"] == 4
    assert result["conflicting_states"] == 1
    assert result["collision_upper_bound"] == pytest.approx(5 / 6)
    assert result["premature_eos_rate"] == pytest.approx(2 / 6)
    assert result["repeated_substring_rate"] == pytest.approx(1 / 6)
    assert result["eos_rate"] == 1
    evaluate_decoder(decoder, prepared)
    assert encoder.calls == ["a", "b", "c", "d", "e"]
    assert decoder.calls == [0, 1, 2, 3] * 2


def test_freeze_decoder_force_distinct():
    encoder = Encoder({"p": 0})
    rows = [row("p", "ac")]
    trits = encoder.encode("p")
    template = CompactDecoder(
        np.ones((MAX_OUTPUT, READOUT_ROWS, DEC_HEADS, KEY_DIM), dtype=np.int8),
        np.ones((DEC_SOURCES, DEC_HEADS, KEY_DIM), dtype=np.int8),
        np.ones((DEC_SOURCES, DEC_HEADS), dtype=np.int8),
        np.full((READOUT_ROWS, 1 << DEC_HEADS), tokenizer.EOS, dtype=np.uint8),
    )
    readout = template.readout.copy()
    a, b, c = tokenizer.encode("abc", 3)
    readout[0, :] = b
    readout[a - tokenizer.EOS, :] = c
    decoder = replace(template, readout=readout)
    assert [decoder.step(trits, prefix).token for prefix in ("", "a", "ac")] == [
        b,
        c,
        tokenizer.EOS,
    ]
    _, steps, _, targets = examples(prepare_evaluation(encoder, rows))
    assert steps.tolist() == [0, 1, 2]
    assert (targets + tokenizer.EOS).tolist() == [a, c, tokenizer.EOS]
    assert decoder.generate(trits) == "b"
    metrics = evaluate_decoder(decoder, prepare_evaluation(encoder, rows))
    assert metrics["exact_match"] == 0
    assert metrics["first_character_accuracy"] == 0
    assert metrics["premature_eos_rate"] == 1
    assert metrics["eos_rate"] == 1
    full = replace(template, readout=np.full_like(template.readout, c))
    metrics = evaluate_decoder(full, prepare_evaluation(encoder, rows))
    assert full.generate(trits) == "c" * MAX_OUTPUT
    assert metrics["eos_rate"] == 0


def test_train_weights_positions():
    rows = [row("a", ""), row("b", "ab"), row("c", "x" * MAX_OUTPUT)]
    encoder = Encoder({"a": 0, "b": 1, "c": 2})
    _, steps, _, targets = examples(prepare_evaluation(encoder, rows))
    assert len(steps) == 20
    assert steps.tolist() == [0, 0, 1, 2, *range(MAX_OUTPUT)]
    assert targets.tolist()[0] == tokenizer.EOS - tokenizer.EOS
    assert torch.equal(training_weights(rows), torch.ones(20))
    raw_first = torch.tensor([2.0, 2, 1, 1, 2, *([1] * 15)])
    torch.testing.assert_close(training_weights(rows, first_weight=2), raw_first / raw_first.mean())
    raw = torch.tensor([1.0, 2 / 4, 1 / 4, 1 / 4, 2 / 17, *([1 / 17] * 15)])
    torch.testing.assert_close(
        training_weights(rows, sentence_normalize=True, first_weight=2), raw / raw.mean()
    )
    with pytest.raises(ValueError):
        training_weights(rows, first_weight=0)


def test_select_use_macros_tiebreakers():
    base = {
        "category_macro_exact_match": 0.4,
        "answer_macro_exact_match": 0.6,
        "exact_match": 0.5,
        "first_character_accuracy": 0.5,
    }
    assert selection_key({**base, "category_macro_exact_match": 0.6}, 100) > selection_key(base, 1)
    assert selection_key({**base, "exact_match": 0.6}, 100) > selection_key(base, 1)
    assert selection_key({**base, "first_character_accuracy": 0.6}, 100) > selection_key(base, 1)
    assert selection_key(base, 0.5) > selection_key(base, 1)


def test_train_entrypoint_no_test_data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    train = [row("train prompt", "a", family="train")]
    valid = [row("validation prompt", "b", family="validation")]
    for name, data in (("train", train), ("validation", valid)):
        (tmp_path / f"{name}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in data))
    encoder = Encoder({"train prompt": 0, "validation prompt": 1})

    class TinyDecoder(torch.nn.Module):
        def __init__(self, _model) -> None:
            super().__init__()
            self.logits = torch.nn.Parameter(torch.zeros(READOUT_ROWS))

        def forward(
            self, sources: torch.Tensor, step: torch.Tensor, positions: torch.Tensor
        ) -> torch.Tensor:
            return self.logits.expand(len(step), -1)

        def freeze(self) -> SimpleNamespace:
            return SimpleNamespace()

    names = (
        "category_macro_exact_match",
        "answer_macro_exact_match",
        "exact_match",
        "first_character_accuracy",
    )
    measures = iter(dict.fromkeys(names, value) for value in (0.8, 0.2))
    output, report = tmp_path / "result.npz", tmp_path / "metrics.json"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "train_decoder",
            "--directory",
            str(tmp_path),
            "--output",
            str(output),
            "--metrics",
            str(report),
            "--epochs",
            "2",
            "--sentence-normalize",
            "--first-weight",
            "2",
        ],
    )
    monkeypatch.setattr(train_decoder, "restore_artifact", lambda _: (None, None))
    monkeypatch.setattr(train_decoder.CompactEncoder, "load", lambda _: encoder)
    monkeypatch.setattr(train_decoder, "BinaryDecoder", TinyDecoder)
    monkeypatch.setattr(train_decoder, "evaluate_decoder", lambda *_: next(measures))
    monkeypatch.setattr(train_decoder, "write_npz", lambda path, _: path.write_bytes(b"weights"))
    monkeypatch.setattr(train_decoder, "sha256", lambda _: "test hash")
    monkeypatch.setattr(torch, "set_num_threads", lambda _: None)
    monkeypatch.setattr(torch, "use_deterministic_algorithms", lambda _: None)
    monkeypatch.setattr(torch, "manual_seed", lambda _: None)
    monkeypatch.setattr(torch, "randperm", torch.arange)
    train_decoder.main()
    saved = json.loads(report.read_text())
    assert saved["epoch"] == 1
    assert saved["sentence_normalize"] is True
    assert saved["first_weight"] == 2
    assert set(saved["sha256"]) == {"train", "validation", "encoder", "teacher", "decoder"}
    assert encoder.calls == ["train prompt", "validation prompt"]
