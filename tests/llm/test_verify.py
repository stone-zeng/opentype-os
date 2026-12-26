import json
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path

import pytest
import torch

from src.llm.tools import verify
from src.llm.tools.export import export
from src.llm.torch_model import TorchConfig, TransformerModel


@pytest.fixture
def assets(tmp_path: Path) -> tuple[Path, Path]:
    torch.manual_seed(14)
    config = TorchConfig(
        enc_len=8,
        chunk_size=3,
        enc_dim=8,
        enc_heads=2,
        enc_key=2,
        enc_value=1,
        enc_ff=10,
        context_size=6,
        dec_dim=8,
        dec_heads=2,
        dec_key=2,
        dec_value=1,
        dec_ff=10,
        max_output=4,
    )
    data = tmp_path / "data"
    data.mkdir()
    for split in ("train", "validation", "test"):
        records = [
            {
                "prompt": f"{split[:2]}{i}",
                "response": "ok",
                "category": category,
                "family": f"family-{split}",
            }
            for i, category in enumerate(("a", "a", "a", "b", "b"))
        ]
        (data / f"{split}.jsonl").write_text(
            "".join(json.dumps(row) + chr(10) for row in records), encoding="utf-8"
        )
    checkpoint = tmp_path / "model.pt"
    torch.save(
        {"config": asdict(config), "state_dict": TransformerModel(config).state_dict()}, checkpoint
    )
    directory = tmp_path / "export"
    export(checkpoint, directory, data)
    checkpoint.unlink()
    return directory, data


def test_export_comparison_and_cli(assets: tuple[Path, Path], tmp_path: Path):
    directory, data = assets
    report = verify.verify(directory, data, limit_per_category=2, batch_size=3)
    assert set(report["splits"]) == {"train", "validation", "test"}
    for split in report["splits"].values():
        assert split["overall"]["count"] == 4
        assert split["categories"]["a"]["count"] == 2
        assert split["categories"]["b"]["count"] == 2
        assert split["overall"]["teacher_tokens"] == 12
        assert split["overall"]["exact_vs_numpy_logit_mismatches"] == 0
        assert split["overall"]["exact_vs_numpy_trit_mismatches"] == 0
        assert split["overall"]["exact_vs_numpy_greedy_mismatches"] == 0
        assert 0 <= split["overall"]["float_answer_accuracy"] <= 1
    output = tmp_path / "report.json"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "src.llm.tools.verify",
            "--artifacts",
            str(directory),
            "--data",
            str(data),
            "--limit-per-category",
            "1",
            "--output",
            str(output),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    assert json.loads(output.read_text())["splits"]["test"]["overall"]["count"] == 2


def test_discrepancy_fails_reported(assets: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch):
    directory, data = assets
    original = verify.artifacts.load

    def bad_reference(*args, **kwargs):
        reference = original(*args, **kwargs)
        original_decode = reference.decode

        def bad_decode(trits, tokens):
            logits = original_decode(trits, tokens)
            logits[..., 3] += 1
            return logits

        reference.decode = bad_decode
        return reference

    monkeypatch.setattr(verify.artifacts, "load", bad_reference)
    with pytest.raises(ValueError, match="disagree"):
        verify.verify(directory, data, limit_per_category=1)


def test_reject_bad_hash_tampering(assets: tuple[Path, Path]):
    directory, data = assets
    with pytest.raises(ValueError, match="positive"):
        verify.verify(directory, data, limit_per_category=0)
    with pytest.raises(ValueError, match="positive"):
        verify.verify(directory, data, batch_size=0)
    train = data / "train.jsonl"
    train.write_text(train.read_text().replace(chr(10), " " + chr(10), 1))
    with pytest.raises(ValueError, match="hash mismatch"):
        verify.verify(directory, data, verify_data=True)
    assert verify.verify(directory, data, limit_per_category=1)["splits"]


def test_float_discrepancy_does_not_fail(
    assets: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
):
    directory, data = assets
    original = TransformerModel.forward

    def altered_float(self, prompt, decoder, return_trits=False):
        result = original(self, prompt, decoder, return_trits=return_trits)
        if return_trits:
            logits, trits = result
            return logits + 0.125, trits
        return result + 0.125

    monkeypatch.setattr(TransformerModel, "forward", altered_float)
    report = verify.verify(directory, data, limit_per_category=1)
    for split in report["splits"].values():
        assert split["overall"]["float_vs_integer_max_logit_abs_difference"] > 0
        assert split["overall"]["exact_vs_numpy_logit_mismatches"] == 0
