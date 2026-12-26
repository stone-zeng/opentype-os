"""Compare exported PyTorch and NumPy inference on stratified examples."""

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
import torch

from src.llm import artifacts, tokenizer
from src.llm.exact import ExactTransformer
from tools.llm.train import batch_tensors, load_data, restore_artifact

ROOT = Path(__file__).resolve().parents[2]


def stratify(rows, limit):
    """Take up to limit examples per category in input order."""
    if limit < 1:
        raise ValueError("limit-per-category must be positive")
    counts = defaultdict(int)
    selected = []
    for row in rows:
        category = row["category"]
        if counts[category] < limit:
            selected.append(row)
            counts[category] += 1
    return selected


def _greedy_reference(reference, trits):
    batch = len(trits)
    tokens = np.full((batch, 1), tokenizer.BOS, dtype=np.int64)
    finished = np.zeros(batch, dtype=bool)
    generated = []
    for _ in range(reference.config["max_output"] + 1):
        next_token = reference.decode(trits, tokens)[:, -1].argmax(axis=-1)
        next_token = np.where(finished, tokenizer.PAD, next_token)
        generated.append(next_token)
        finished |= next_token == tokenizer.EOS
        if finished.all():
            break
        tokens = np.concatenate((tokens, next_token[:, None]), axis=1)
    return np.stack(generated, axis=1)


def _answer(tokens, max_output):
    tokens = list(map(int, tokens))
    has_eos = tokenizer.EOS in tokens
    sequence = tokens[: tokens.index(tokenizer.EOS)] if has_eos else tokens[:max_output]
    return tokenizer.decode(sequence), has_eos


def _summarize(records):
    count = len(records)
    token_count = sum(item["teacher_tokens"] for item in records)
    return {
        "count": count,
        "teacher_tokens": token_count,
        "exact_vs_numpy_trit_mismatches": sum(item["exact_trit_mismatches"] for item in records),
        "exact_vs_numpy_logit_mismatches": sum(item["exact_logit_mismatches"] for item in records),
        "exact_vs_numpy_argmax_mismatches": sum(
            item["exact_argmax_mismatches"] for item in records
        ),
        "exact_vs_numpy_greedy_mismatches": sum(
            not item["exact_greedy_matches_numpy"] for item in records
        ),
        "float_vs_integer_trit_mismatches": sum(item["float_trit_mismatches"] for item in records),
        "float_vs_integer_argmax_mismatches": sum(
            item["float_argmax_mismatches"] for item in records
        ),
        "float_vs_integer_argmax_disagreement_rate": sum(
            item["float_argmax_mismatches"] for item in records
        )
        / token_count,
        "float_vs_integer_max_logit_abs_difference": max(
            item["float_max_logit_abs_difference"] for item in records
        ),
        "float_vs_integer_greedy_disagreements": sum(
            not item["float_greedy_matches_integer"] for item in records
        ),
        "float_answer_accuracy": sum(item["float_answer_correct"] for item in records) / count,
        "integer_answer_accuracy": sum(item["integer_answer_correct"] for item in records) / count,
        "float_eos_rate": sum(item["float_eos"] for item in records) / count,
        "integer_eos_rate": sum(item["integer_eos"] for item in records) / count,
    }


def load_models(artifact_directory, data_directory, *, verify_data=False):
    """Reconstruct both models from verified NPZ, optionally checking dataset hashes."""
    model, _ = restore_artifact(artifact_directory)
    reference = artifacts.load(
        artifact_directory, integer=True, data_directory=data_directory, verify_data=verify_data
    )
    return model.eval(), reference


def verify(
    artifact_directory, data_directory, limit_per_category=3, batch_size=32, *, verify_data=False
):
    """Check exact parity and report float discrepancies and answer accuracy."""
    if batch_size < 1:
        raise ValueError("batch_size must be positive")
    torch.set_num_threads(1)
    model, reference = load_models(artifact_directory, data_directory, verify_data=verify_data)
    config = model.config
    exact = ExactTransformer(model).eval()
    exact.exp_lut.copy_(torch.from_numpy(reference.exp_lut))
    data = load_data(Path(data_directory))
    results = {}
    with torch.no_grad():
        for split, all_rows in data.items():
            rows = stratify(all_rows, limit_per_category)
            records = []
            for start in range(0, len(rows), batch_size):
                batch = rows[start : start + batch_size]
                prompt, decoder, target = batch_tensors(batch, config, torch.device("cpu"))
                float_logits, float_trits = model(prompt, decoder, return_trits=True)
                exact_logits, exact_trits = exact(prompt, decoder, return_trits=True)
                np_trits = reference.encode(prompt.numpy())
                np_logits = reference.decode(np_trits, decoder.numpy())
                valid = target.numpy() != tokenizer.PAD
                int_logits = exact_logits.numpy() * 32
                tri_diff = exact_trits.numpy() != np_trits
                log_diff = int_logits[..., 2:] != np_logits[..., 2:]
                int_argmax = int_logits[..., 2:].argmax(axis=-1)
                np_argmax = np_logits[..., 2:].argmax(axis=-1)
                float_argmax = float_logits.numpy()[..., 2:].argmax(axis=-1)
                exact_generated = exact.generate(prompt).numpy()
                numpy_generated = _greedy_reference(reference, np_trits)
                float_generated = model.generate(prompt).numpy()
                for i, row in enumerate(batch):
                    exact_answer, exact_eos = _answer(exact_generated[i], config.max_output)
                    numpy_answer, numpy_eos = _answer(numpy_generated[i], config.max_output)
                    float_answer, float_eos = _answer(float_generated[i], config.max_output)
                    record = {
                        "prompt": row["prompt"],
                        "expected": row["response"],
                        "category": row["category"],
                        "float_answer": float_answer,
                        "integer_answer": exact_answer,
                        "float_eos": float_eos,
                        "integer_eos": exact_eos,
                        "teacher_tokens": int(valid[i].sum()),
                        "exact_trit_mismatches": int(tri_diff[i].sum()),
                        "exact_logit_mismatches": int(log_diff[i][valid[i]].sum()),
                        "exact_argmax_mismatches": int(
                            ((int_argmax[i] != np_argmax[i]) & valid[i]).sum()
                        ),
                        "exact_greedy_matches_numpy": (exact_answer, exact_eos)
                        == (numpy_answer, numpy_eos),
                        "float_trit_mismatches": int((float_trits[i].numpy() != np_trits[i]).sum()),
                        "float_argmax_mismatches": int(
                            ((float_argmax[i] != np_argmax[i]) & valid[i]).sum()
                        ),
                        "float_max_logit_abs_difference": float(
                            np.max(
                                np.abs(
                                    float_logits[i].numpy()[valid[i], 2:]
                                    - np_logits[i][valid[i], 2:] / 32
                                )
                            )
                        ),
                        "float_greedy_matches_integer": (float_answer, float_eos)
                        == (exact_answer, exact_eos),
                        "float_answer_correct": float_answer == row["response"] and float_eos,
                        "integer_answer_correct": exact_answer == row["response"] and exact_eos,
                    }
                    if (
                        record["exact_trit_mismatches"]
                        or record["exact_logit_mismatches"]
                        or record["exact_argmax_mismatches"]
                        or not record["exact_greedy_matches_numpy"]
                    ):
                        raise ValueError(
                            f"exact model and NumPy reference disagree in {split}: {row['prompt']!r}"
                        )
                    records.append(record)
            categories = sorted({record["category"] for record in records})
            results[split] = {
                "overall": _summarize(records),
                "categories": {
                    category: _summarize([r for r in records if r["category"] == category])
                    for category in categories
                },
                "examples": records,
            }
    return {
        "artifacts": str(artifact_directory),
        "data": str(data_directory),
        "limit_per_category": limit_per_category,
        "accuracy_definition": "generated text equals expected response and EOS is emitted",
        "splits": results,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--artifacts", type=Path, default=ROOT / "assets/llm")
    parser.add_argument("--data", type=Path, default=ROOT / "assets/llm")
    parser.add_argument("--verify-original-data", action="store_true")
    parser.add_argument("--limit-per-category", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--output", type=Path, default=ROOT / "build/llm/verification.json")
    args = parser.parse_args()
    report = verify(
        args.artifacts,
        args.data,
        args.limit_per_category,
        args.batch_size,
        verify_data=args.verify_original_data,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2, allow_nan=False) + chr(10), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                split: {"overall": value["overall"], "categories": value["categories"]}
                for split, value in report["splits"].items()
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
