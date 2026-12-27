"""Fast tests for the end-to-end compact trainer."""

import json
import sys
from pathlib import Path

import numpy as np
import pytest
import torch

from src.llm import tokenizer
from src.llm.tools.train_compact import (
    BalancedSampler,
    BinaryDecoderNet,
    CompactEncoderNet,
    Config,
    calibrate_readout,
    decoder_loss,
    evaluate,
    load_rows,
    soft_trit_one_hot,
    train,
)


def make_rows(directory: Path) -> None:
    rows = {
        "train": [
            {"prompt": "read file", "response": "ls", "category": "shell", "family": "a"},
            {"prompt": "copy a b", "response": "cp", "category": "shell", "family": "b"},
            {"prompt": "2 + 2", "response": "4", "category": "reasoning", "family": "c"},
            {
                "prompt": "what is a font",
                "response": "text",
                "category": "typography",
                "family": "d",
            },
        ],
        "validation": [
            {"prompt": "dear file", "response": "ls", "category": "shell", "family": "e"},
            {"prompt": "copy b a", "response": "cp", "category": "shell", "family": "f"},
            {"prompt": "3 + 1", "response": "4", "category": "reasoning", "family": "g"},
        ],
    }
    for split, values in rows.items():
        (directory / f"{split}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in values))


def make_training_rows() -> list[dict[str, str]]:
    return [
        {"prompt": "read file", "response": "ls", "category": "shell", "family": "a"},
        {"prompt": "copy a b", "response": "cp", "category": "shell", "family": "b"},
    ]


def assert_all_parameters_have_gradient(model: torch.nn.Module) -> None:
    missing = [name for name, parameter in model.named_parameters() if parameter.grad is None]
    zero = [
        name
        for name, parameter in model.named_parameters()
        if parameter.grad is not None and not bool(parameter.grad.abs().max() > 0)
    ]
    assert not missing, f"missing gradients: {missing}"
    assert not zero, f"zero gradients: {zero}"


def test_encoder_freeze_shape_and_integer_equivalence() -> None:
    torch.manual_seed(2)
    model = CompactEncoderNet(8)
    frozen = model.freeze()
    assert frozen.version == 2
    assert frozen.scores.shape == (95, 778, 4)
    assert frozen.values.shape == (778, 4, 4)
    for prompt in ("", "read file", "copy a b", "x" * 35):
        continuous = model([prompt])[0].detach().numpy()
        integer = frozen.encode(prompt)
        np.testing.assert_array_equal(continuous, integer)


def test_encoder_stage1_all_parameters_have_gradient() -> None:
    torch.manual_seed(11)
    rows = make_training_rows()
    model = CompactEncoderNet()
    _, raw = model.forward_with_raw([row["prompt"] for row in rows])
    classifier = torch.nn.Sequential(
        torch.nn.Linear(3 * 6, 64), torch.nn.GELU(), torch.nn.Linear(64, 2)
    )
    loss = torch.nn.functional.cross_entropy(
        classifier(soft_trit_one_hot(raw).flatten(1)), torch.tensor([0, 1])
    )
    loss.backward()
    assert_all_parameters_have_gradient(model)


def test_encoder_mixed_length_batch_has_finite_gradients() -> None:
    torch.manual_seed(13)
    model = CompactEncoderNet()
    _, raw = model.forward_with_raw(["x", "x" * 8, "x" * 35])
    assert torch.isfinite(raw).all()
    raw.sum().backward()
    for parameter in model.parameters():
        assert parameter.grad is not None
        assert torch.isfinite(parameter.grad).all()


def test_stage2_encoder_and_decoder_all_parameters_have_gradient() -> None:
    torch.manual_seed(12)
    rows = make_training_rows()
    encoder = CompactEncoderNet()
    decoder = BinaryDecoderNet()
    _, raw = encoder.forward_with_raw([row["prompt"] for row in rows])
    decoder_loss(decoder, raw, rows, 2.0, 0.2, 0.1).backward()
    assert_all_parameters_have_gradient(encoder)
    assert_all_parameters_have_gradient(decoder)


def test_decoder_freeze_shape_and_integer_step() -> None:
    torch.manual_seed(3)
    model = BinaryDecoderNet()
    frozen = model.freeze()
    assert frozen.version == 2
    state = torch.tensor([[0.0] * 6, [1.0, -1, 0, 1, -1, 0]])
    logits, sums = model.step(state, torch.zeros((2, 1), dtype=torch.long), 0)
    for index, trits in enumerate(state.to(dtype=torch.int64).tolist()):
        reference = frozen.step(trits, "")
        np.testing.assert_allclose(sums[index].detach().numpy(), reference.sums, rtol=0, atol=1e-6)
        assert reference.code == sum(int(bit) << head for head, bit in enumerate(sums[index] >= 0))
        assert int(logits[index].argmax()) + tokenizer.EOS == reference.token
    assert logits.shape == (2, 96)


def test_balanced_sampler_visits_categories() -> None:
    rows = [
        {"prompt": str(i), "response": str(i % 2), "category": category, "family": str(i)}
        for i, category in enumerate(("a", "a", "a", "b"))
    ]
    sampler = BalancedSampler(rows, 4)
    sampled = [rows[i]["category"] for i in sampler.sample(200)]
    assert set(sampled) == {"a", "b"}
    assert sampled.count("b") > 50


def test_three_stage_smoke_writes_diagnostics(tmp_path: Path) -> None:
    make_rows(tmp_path)
    train_rows, validation_rows = load_rows(tmp_path, "train"), load_rows(tmp_path, "validation")
    encoder, decoder, report = train(
        train_rows,
        validation_rows,
        Config(
            stage1_epochs=1,
            stage2_epochs=1,
            stage3_epochs=1,
            batch_size=2,
            steps_per_epoch=1,
            calibrate_readout=True,
        ),
    )
    assert encoder.version == decoder.version == 2
    assert {"stage", "epoch"} <= set(report["history"][0])
    assert report["validation"]["count"] == len(validation_rows)
    result = evaluate(encoder, decoder, validation_rows)
    assert result.count == 3
    assert result.step0_active_heads >= 0


def test_calibration_uses_only_rows() -> None:
    torch.manual_seed(5)
    encoder = CompactEncoderNet(8).freeze()
    decoder = BinaryDecoderNet().freeze()
    rows = [{"prompt": "x", "response": "a", "category": "a", "family": "x"}]
    calibrated = calibrate_readout(encoder, decoder, rows)
    assert calibrated.version == 2
    assert calibrated.queries is decoder.queries
    assert calibrated.readout.shape == decoder.readout.shape


def test_test_split_is_rejected(tmp_path: Path) -> None:
    (tmp_path / "test.jsonl").write_text("{}\n")
    with pytest.raises(ValueError, match="only train and validation"):
        load_rows(tmp_path, "test")


def test_main_writes_models_and_report(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    make_rows(tmp_path)
    output = tmp_path / "out"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "train_compact",
            "--directory",
            str(tmp_path),
            "--output",
            str(output),
            "--stage1-epochs",
            "1",
            "--stage2-epochs",
            "1",
            "--stage3-epochs",
            "1",
            "--batch-size",
            "2",
            "--steps-per-epoch",
            "1",
        ],
    )
    from src.llm.tools.train_compact import main

    main()
    encoder = np.load(output / "encoder.npz")
    decoder = np.load(output / "decoder.npz")
    report = json.loads((output / "report.json").read_text())
    assert encoder["version"].item() == decoder["version"].item() == 2
    assert report["validation"]["count"] == 3
    assert "test" not in report["sha256"]
