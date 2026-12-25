"""Check deterministic exports and verification of saved model artifacts."""

import builtins
import json
from dataclasses import asdict

import numpy as np
import pytest
import torch

from src import ROOT
from src.llm.artifacts import load, sha256
from src.llm.torch_model import TorchConfig, TransformerModel
from tools.llm.export import export


@pytest.fixture
def checkpoint(tmp_path):
    config = TorchConfig(
        enc_len=10,
        chunk_size=4,
        enc_dim=12,
        enc_heads=2,
        enc_key=3,
        enc_value=2,
        enc_ff=16,
        dec_dim=16,
        dec_heads=2,
        dec_key=3,
        dec_value=2,
        dec_ff=24,
        max_output=5,
    )
    torch.manual_seed(7)
    model = TransformerModel(config)
    path = tmp_path / "checkpoint.pt"
    torch.save(
        {"config": asdict(config), "state_dict": model.state_dict(), "epoch": 1, "seed": 7}, path
    )
    for split in ("train", "validation", "test"):
        (tmp_path / f"{split}.jsonl").write_text("{}\n", encoding="utf-8")
    return path, config


def test_repeated_exports_match_and_load_without_torch(checkpoint, tmp_path):
    path, config = checkpoint
    a, b = tmp_path / "a", tmp_path / "b"
    export(path, a, tmp_path)
    export(path, b, tmp_path)
    for name in ("model.npz", "config.json", "manifest.json"):
        assert (a / name).read_bytes() == (b / name).read_bytes()
    model = load(a, data_directory=tmp_path)
    assert model.config == asdict(config)
    prompt = np.array([[3, 4, 0, 0, 0, 0, 0, 0, 0, 0]])
    assert model.encode(prompt).shape == (1, 6)
    assert load(a, integer=True, data_directory=tmp_path).encode(prompt).shape == (1, 6)


def test_tampering_is_detected(checkpoint, tmp_path):
    path, _ = checkpoint
    output = tmp_path / "out"
    export(path, output, tmp_path)
    (output / "model.npz").write_bytes(b"bad")
    with pytest.raises(ValueError, match="hash mismatch"):
        load(output, data_directory=tmp_path)


def test_data_must_match_manifest(checkpoint, tmp_path):
    path, _ = checkpoint
    output = tmp_path / "out"
    manifest = export(path, output, tmp_path)
    assert manifest["sha256"]["train.jsonl"]
    (tmp_path / "train.jsonl").write_text(json.dumps({"prompt": "changed"}), encoding="utf-8")
    assert load(output, data_directory=tmp_path)
    with pytest.raises(ValueError, match="train.jsonl"):
        load(output, data_directory=tmp_path, verify_data=True)


def test_reference_load_and_inference_need_no_torch_import(checkpoint, tmp_path, monkeypatch):
    path, _ = checkpoint
    output = tmp_path / "out"
    export(path, output, tmp_path)
    real_import = builtins.__import__

    def guard(name, *args, **kwargs):
        if name == "torch" or name.startswith("torch."):
            raise AssertionError("runtime attempted to import torch")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", guard)
    assert isinstance(load(output, integer=True, data_directory=tmp_path).generate("a")[0], str)


def test_export_rejects_checkpoint_trained_on_different_data(checkpoint, tmp_path):
    path, _ = checkpoint
    saved = torch.load(path, weights_only=True)
    saved["provenance"] = {
        "dataset_sha256": {
            split: sha256(tmp_path / f"{split}.jsonl") for split in ("train", "validation", "test")
        }
    }
    torch.save(saved, path)
    export(path, tmp_path / "ok", tmp_path)
    (tmp_path / "train.jsonl").write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="checkpoint dataset hash mismatch: train"):
        export(path, tmp_path / "bad", tmp_path)


def test_manifest_keeps_summary_and_discards_local_paths(checkpoint, tmp_path):
    path, _ = checkpoint
    saved = torch.load(path, weights_only=True)
    saved["provenance"] = {
        "training_args": {"seed": 17, "data": "/tmp/private-dataset", "epochs": 10},
        "resume_provenance": {"training_args": {"output": "/tmp/private-run"}},
    }
    torch.save(saved, path)
    metrics = {
        "history": [{"private": "do not keep"}],
        "resumed_from": "/tmp/private-run",
        "exact_forward": True,
        "exact_match_definition": "matches response",
        "splits": {
            "train": {
                "count": 2,
                "exact_match": 0.5,
                "categories": {"font": {"count": 2, "exact_match": 0.5}},
            },
            "test": None,
        },
    }
    result = export(path, tmp_path / "out", tmp_path, metrics)
    assert result["metrics"]["splits"]["train"]["exact_match"] == 0.5
    assert result["metrics"]["splits"]["test"] is None
    assert result["training_provenance"]["training_args"] == {"seed": 17, "epochs": 10}
    assert "private" not in json.dumps(result)


def test_export_records_source_manifest_hash_on_resume(checkpoint, tmp_path):
    path, _ = checkpoint
    saved = torch.load(path, weights_only=True)
    saved["provenance"] = {
        "resume_artifact_manifest_sha256": "a" * 64,
        "resume_artifact_manifest": {"large": "not copied"},
    }
    torch.save(saved, path)
    result = export(path, tmp_path / "out", tmp_path)
    assert result["training_provenance"]["resume_artifact_manifest_sha256"] == "a" * 64
    assert "resume_artifact_manifest" not in result["training_provenance"]


def test_export_records_external_dataset_spec_hash(checkpoint, tmp_path):
    path, _ = checkpoint
    spec = tmp_path / "dataset_spec.json"
    spec.write_text(json.dumps({"source": "custom"}) + "\n", encoding="utf-8")
    result = export(path, tmp_path / "out", tmp_path)
    assert result["dataset_spec_sha256"] == sha256(spec)
    assert result["source_sha256"]["tools/llm/build_dataset.py"] == sha256(
        ROOT / "tools/llm/build_dataset.py"
    )
