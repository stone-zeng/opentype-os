"""Read and verify a trained model without importing the training framework."""

import hashlib
import json
from pathlib import Path

import numpy as np

from src.llm.reference import Reference, _integer

ARTIFACT_VERSION = 1


def sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(
    directory: str | Path,
    *,
    integer: bool = False,
    data_directory: str | Path | None = None,
    verify_data: bool = False,
) -> Reference:
    """Load verified weights. Optionally verify the training data snapshots too.

    Dataset files may evolve independently of already trained weights. Pass
    verify_data=True when checking that the original splits remain unchanged.
    """
    directory = Path(directory)
    data_directory = Path(data_directory) if data_directory is not None else directory
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("version") != ARTIFACT_VERSION:
        raise ValueError("unsupported artifact version")
    required = {"model.npz", "config.json", "train.jsonl", "validation.jsonl", "test.jsonl"}
    if set(manifest.get("sha256", {})) != required:
        raise ValueError("artifact manifest has missing or unexpected files")
    for name, expected in manifest["sha256"].items():
        if Path(name).name != name:
            raise ValueError("invalid artifact path")
        if name.endswith(".jsonl") and not verify_data:
            continue
        source = (
            data_directory
            if name in {"train.jsonl", "validation.jsonl", "test.jsonl"}
            else directory
        )
        if sha256(source / name) != expected:
            raise ValueError(f"artifact hash mismatch: {name}")
    config = json.loads((directory / "config.json").read_text(encoding="utf-8"))
    with np.load(directory / "model.npz", allow_pickle=False) as archive:
        lut = archive["lut.exp_q30"]
        if lut.shape != (4097,) or lut.dtype != np.int64 or np.any(lut <= 0):
            raise ValueError("invalid exponential table")
        weights = {name[2:]: archive[name] for name in archive.files if name.startswith("f.")}
        integers = {name[2:]: archive[name] for name in archive.files if name.startswith("q.")}
        expected = manifest["tensors"]
        if (
            set(weights) != set(expected)
            or set(integers) != set(expected)
            or set(archive.files)
            != {"lut.exp_q30", *[f"f.{n}" for n in expected], *[f"q.{n}" for n in expected]}
        ):
            raise ValueError("artifact tensor names do not match manifest")
        for name, value in weights.items():
            if list(value.shape) != expected[name] or value.dtype != np.float32:
                raise ValueError(f"invalid tensor: {name}")
            if (
                integers[name].dtype != np.int8
                or not np.all(np.isfinite(value))
                or not np.array_equal(integers[name], _integer(value))
            ):
                raise ValueError(f"invalid quantized tensor: {name}")
    return Reference(config, weights, integer=integer, exp_lut=lut)
