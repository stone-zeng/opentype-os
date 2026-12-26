"""Export an auditable, deterministic NumPy model from a trained checkpoint."""

import argparse
import io
import json
import os
import platform
import zipfile
from dataclasses import asdict
from pathlib import Path

import numpy as np
import torch

from src.llm.artifacts import ARTIFACT_VERSION, sha256
from src.llm.quant import _EXP_LUT
from src.llm.reference import _integer
from src.llm.torch_model import TorchConfig, TransformerModel

ROOT = Path(__file__).resolve().parents[2]


def write_json(path, value):
    path.write_text(
        json.dumps(value, sort_keys=True, indent=2, allow_nan=False) + "\n", encoding="utf-8"
    )


def write_npz(path, arrays):
    """Fix entry order and timestamps so exports of the same arrays match."""
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, array in sorted(arrays.items()):
            data = io.BytesIO()
            np.lib.format.write_array(data, np.ascontiguousarray(array), allow_pickle=False)
            entry = zipfile.ZipInfo(name + ".npy", (1980, 1, 1, 0, 0, 0))
            entry.compress_type = zipfile.ZIP_DEFLATED
            entry.external_attr = 0o600 << 16
            archive.writestr(
                entry, data.getvalue(), compress_type=zipfile.ZIP_DEFLATED, compresslevel=9
            )


def summarize_metrics(report):
    """Retain evaluation results, excluding epoch logs and local file paths."""
    if not report:
        return {}
    keys = ("count", "exact_match", "macro_exact_match", "eos_rate", "invalid_token_rate")
    splits = {}
    for split, values in report.get("splits", {}).items():
        if values is None:
            splits[split] = None
            continue
        item = {key: values[key] for key in keys if key in values}
        item["categories"] = {
            name: {key: category[key] for key in keys if key in category}
            for name, category in values.get("categories", {}).items()
        }
        splits[split] = item
    return {
        "exact_forward": report.get("exact_forward"),
        "exact_match_definition": report.get("exact_match_definition"),
        "splits": splits,
    }


def summarize_provenance(provenance):
    """Keep reproducibility information without host-specific paths or logs."""
    if not provenance:
        return None
    args = provenance.get("training_args", {})
    keys = (
        "seed",
        "epochs",
        "batch_size",
        "learning_rate",
        "patience",
        "code_loss",
        "exact",
        "device",
        "threads",
        "chunk_size",
        "small",
        "no_fake_quant",
        "eval_test",
    )
    return {
        "dataset_sha256": provenance.get("dataset_sha256"),
        "training_args": {key: args[key] for key in keys if key in args},
        "resume_checkpoint_sha256": provenance.get("resume_checkpoint_sha256"),
        "resume_artifact_manifest_sha256": provenance.get("resume_artifact_manifest_sha256"),
        "resume_provenance": summarize_provenance(provenance.get("resume_provenance")),
    }


def export(checkpoint, directory, data, metrics=None):
    checkpoint, directory, data = Path(checkpoint), Path(directory), Path(data)
    saved = torch.load(checkpoint, map_location="cpu", weights_only=True)
    config = TorchConfig(**saved["config"])
    provenance = saved.get("provenance")
    if provenance and provenance.get("dataset_sha256"):
        for split, expected in provenance["dataset_sha256"].items():
            if split not in {"train", "validation", "test"}:
                raise ValueError("invalid dataset split in checkpoint")
            if sha256(data / f"{split}.jsonl") != expected:
                raise ValueError(f"checkpoint dataset hash mismatch: {split}")
    model = TransformerModel(config)
    model.load_state_dict(saved["state_dict"], strict=True)
    arrays, shapes = {}, {}
    for name, tensor in model.state_dict().items():
        array = tensor.detach().cpu().numpy().astype(np.float32)
        if not np.all(np.isfinite(array)):
            raise ValueError(f"nonfinite tensor: {name}")
        arrays["f." + name] = array
        arrays["q." + name] = _integer(array).astype(np.int8)
        shapes[name] = list(array.shape)
    arrays["lut.exp_q30"] = _EXP_LUT
    directory.mkdir(parents=True, exist_ok=True)
    write_npz(directory / "model.npz", arrays)
    write_json(directory / "config.json", asdict(config))
    names = ["model.npz", "config.json", "train.jsonl", "validation.jsonl", "test.jsonl"]
    hashes = {
        name: sha256(directory / name if name in names[:2] else data / name) for name in names
    }
    dataset_spec = data / "dataset_spec.json"
    manifest = {
        "version": ARTIFACT_VERSION,
        "sha256": hashes,
        "tensors": shapes,
        "checkpoint_sha256": sha256(checkpoint),
        "training_provenance": summarize_provenance(provenance),
        "seed": saved.get("seed"),
        "epoch": saved.get("epoch"),
        "python": platform.python_version(),
        "numpy": np.__version__,
        "torch": torch.__version__,
        "source_sha256": {
            path: sha256(ROOT / path)
            for path in (
                "tools/llm/build_dataset.py",
                "tools/llm/train.py",
                "tools/llm/export.py",
                "tools/llm/verify.py",
                "src/llm/torch_model.py",
                "src/llm/exact.py",
                "src/llm/reference.py",
                "src/llm/quant.py",
                "src/llm/tokenizer.py",
            )
        },
        "quantization": {
            "scale": 32,
            "minimum": -127,
            "maximum": 127,
            "rounding": "nearest_ties_away",
        },
        "integer_reference": "integer-rms-isqrt-exp-lut-v1",
        "float_reference": "torch-fake-quant-v1",
        "metrics": summarize_metrics(metrics),
    }
    if dataset_spec.is_file():
        manifest["dataset_spec_sha256"] = sha256(dataset_spec)
    write_json(directory / "manifest.json", manifest)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--output", type=Path, default=ROOT / "assets/llm")
    parser.add_argument("--data", type=Path, default=ROOT / "assets/llm")
    parser.add_argument("--metrics", type=Path)
    args = parser.parse_args()
    metrics = json.loads(args.metrics.read_text(encoding="utf-8")) if args.metrics else {}
    export(args.checkpoint, args.output, args.data, metrics)
    print(os.fspath(args.output))


if __name__ == "__main__":
    main()
