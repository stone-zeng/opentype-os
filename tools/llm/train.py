"""Train and evaluate the experimental ternary-context transformer.

Run as python -m tools.llm.train. The test split is evaluated only after the
best validation checkpoint is selected. Pass --resume-artifact assets/llm
to initialize from the exported weights. Training checkpoints default to build/.
"""

import argparse
import hashlib
import json
import random
import re
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import asdict
from pathlib import Path
from typing import Literal, TypedDict, overload

import numpy as np
import torch
from torch.nn import functional as F

from src.llm.torch_model import BOS, EOS, PAD, TorchConfig, TransformerModel

ROOT = Path(__file__).resolve().parents[2]


class DatasetRow(TypedDict):
    prompt: str
    response: str
    category: str
    family: str


def restore_artifact(directory, device="cpu"):
    """Restore verified float weights and their manifest without requiring original data."""
    from src.llm import artifacts

    directory = Path(directory)
    reference = artifacts.load(directory)
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    model = TransformerModel(TorchConfig(**reference.config)).to(device)
    weights = {
        name: torch.from_numpy(value.copy()).to(device) for name, value in reference.weights.items()
    }
    model.load_state_dict(weights, strict=True)
    return model, manifest


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.casefold()).strip()


@overload
def load_data(
    directory: Path, return_hashes: Literal[False] = False, *, splits: Iterable[str] = ...
) -> dict[str, list[DatasetRow]]: ...


@overload
def load_data(
    directory: Path, return_hashes: Literal[True], *, splits: Iterable[str] = ...
) -> tuple[dict[str, list[DatasetRow]], dict[str, str]]: ...


@overload
def load_data(
    directory: Path, return_hashes: bool, *, splits: Iterable[str] = ...
) -> dict[str, list[DatasetRow]] | tuple[dict[str, list[DatasetRow]], dict[str, str]]: ...


def load_data(directory, return_hashes=False, *, splits=("train", "validation", "test")):
    data = {}
    seen = {}
    seen_families = {}
    hashes = {}
    for split in splits:
        rows = []
        content = (directory / f"{split}.jsonl").read_bytes()
        hashes[split] = hashlib.sha256(content).hexdigest()
        for line in content.decode("utf-8").splitlines():
            row = json.loads(line)
            if not all(
                isinstance(row.get(key), str)
                for key in ("prompt", "response", "category", "family")
            ):
                raise ValueError(f"invalid {split} row")
            key = normalize(row["prompt"])
            if key in seen and seen[key][0] != split:
                raise ValueError(
                    f"normalized prompt occurs in both {seen[key][0]} and {split}: {key}"
                )
            if key in seen and seen[key][1] != row["response"]:
                raise ValueError(f"conflicting responses for normalized prompt in {split}: {key}")
            seen[key] = (split, row["response"])
            family = normalize(row["family"])
            if family in seen_families and seen_families[family] != split:
                raise ValueError(
                    f"family occurs in both {seen_families[family]} and {split}: {family}"
                )
            seen_families[family] = split
            rows.append(row)
        if not rows:
            raise ValueError(f"empty split: {split}")
        data[split] = rows
    return (data, hashes) if return_hashes else data


def encode_text(text: str) -> list[int]:
    if any(not 32 <= ord(char) <= 126 for char in text):
        raise ValueError(f"non-printable ASCII in {text!r}")
    return [ord(char) - 32 + 3 for char in text]


def batch_tensors(rows, config, device):
    prompts, inputs, targets = [], [], []
    for row in rows:
        prompt = encode_text(row["prompt"])
        answer = encode_text(row["response"])
        if len(prompt) > config.enc_len:
            raise ValueError(f"prompt exceeds {config.enc_len} characters: {row['prompt']!r}")
        if len(answer) > config.max_output:
            raise ValueError(
                f"response exceeds {config.max_output} characters: {row['response']!r}"
            )
        target = [*answer, EOS]
        decoder = [BOS, *target[:-1]]
        prompts.append(prompt + [PAD] * (config.enc_len - len(prompt)))
        inputs.append(decoder + [PAD] * (config.max_output + 1 - len(decoder)))
        targets.append(target + [PAD] * (config.max_output + 1 - len(target)))
    return tuple(
        torch.tensor(x, dtype=torch.long, device=device) for x in (prompts, inputs, targets)
    )


def balanced_order(rows, rng):
    """Sample category, response, then prompt uniformly at each level."""
    categories = defaultdict(lambda: defaultdict(list))
    for index, row in enumerate(rows):
        categories[row["category"]][row["response"]].append(index)
    names = sorted(categories)
    order = []
    for _ in rows:
        category = rng.choice(names)
        response = rng.choice(sorted(categories[category]))
        order.append(rng.choice(categories[category][response]))
    return order


def make_response_codes(rows, context_size, seed):
    """Assign deterministic distinct trit targets to training responses only."""
    responses = sorted({row["response"] for row in rows})
    capacity = 3**context_size
    if len(responses) > capacity:
        raise ValueError("more distinct training responses than ternary codes")
    codes = random.Random(seed).sample(range(capacity), len(responses))
    return {
        response: [((code // (3**i)) % 3) - 1 for i in range(context_size)]
        for response, code in zip(responses, codes, strict=True)
    }


def teacher_forced_loss(model, rows, device, batch_size):
    model.eval()
    total_loss, total_tokens = 0.0, 0
    with torch.no_grad():
        for start in range(0, len(rows), batch_size):
            prompt, decoder, target = batch_tensors(
                rows[start : start + batch_size], model.config, device
            )
            logits = model(prompt, decoder)
            loss = F.cross_entropy(
                logits.reshape(-1, model.config.vocab),
                target.reshape(-1),
                ignore_index=PAD,
                reduction="sum",
            )
            total_loss += loss.item()
            total_tokens += (target != PAD).sum().item()
    return total_loss / total_tokens


def evaluate(model, rows, device, batch_size):
    model.eval()
    records = []
    collisions = defaultdict(set)
    with torch.no_grad():
        states = []
        representatives = {}
        for start in range(0, len(rows), batch_size):
            batch = rows[start : start + batch_size]
            prompt, _, _ = batch_tensors(batch, model.config, device)
            trits = model.encode(prompt).cpu()
            for item, state in zip(prompt, trits.tolist(), strict=True):
                key = tuple(state)
                states.append(key)
                representatives.setdefault(key, item)
        predictions = {}
        keys = list(representatives)
        for start in range(0, len(keys), batch_size):
            batch_keys = keys[start : start + batch_size]
            prompt = torch.stack([representatives[key] for key in batch_keys])
            generated = model.generate(prompt).cpu().tolist()
            predictions.update(zip(batch_keys, generated, strict=True))
        for row, key in zip(rows, states, strict=True):
            state = tuple(round(value) for value in key)
            tokens = predictions[key]
            collisions[state].add(row["response"])
            eos = EOS in tokens
            sequence = tokens[: tokens.index(EOS)] if eos else tokens[: model.config.max_output]
            invalid = any(token < 3 or token > 97 for token in sequence)
            text = "".join(chr(token - 3 + 32) for token in sequence if 3 <= token <= 97)
            repeats = any(
                text[i : i + 3] == text[i + 3 : i + 6] for i in range(max(0, len(text) - 5))
            )
            records.append((row, state, eos, invalid, text, repeats))

    def summarize(items):
        count = len(items)
        states = {item[1] for item in items}
        conflicting = sum(len(collisions[state]) > 1 for state in states)
        return {
            "count": count,
            "exact_match": sum(text == row["response"] for row, _, _, _, text, _ in items) / count,
            "invalid_token_rate": sum(invalid for _, _, _, invalid, _, _ in items) / count,
            "eos_rate": sum(eos for _, _, eos, _, _, _ in items) / count,
            "premature_eos_rate": sum(
                eos and len(text) < len(row["response"]) for row, _, eos, _, text, _ in items
            )
            / count,
            "capped_without_eos_rate": sum(not eos for _, _, eos, _, _, _ in items) / count,
            "repeated_substring_rate": sum(repeat for _, _, _, _, _, repeat in items) / count,
            "occupied_states": len(states),
            "conflicting_states": conflicting,
            "conflicting_state_rate": conflicting / len(states),
            "conflicting_example_rate": sum(len(collisions[state]) > 1 for _, state, *_ in items)
            / count,
        }

    categories = sorted({row["category"] for row in rows})
    result = summarize(records)
    result["categories"] = {
        category: summarize([record for record in records if record[0]["category"] == category])
        for category in categories
    }
    result["macro_exact_match"] = sum(
        metrics["exact_match"] for metrics in result["categories"].values()
    ) / len(categories)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data", type=Path, default=ROOT / "assets/llm")
    parser.add_argument("--output", type=Path, default=ROOT / "build/llm")
    parser.add_argument(
        "--retain-checkpoint", type=Path, help="Optional stable training checkpoint path"
    )
    parser.add_argument("--device", choices=("cpu", "mps"), default="cpu")
    resume_group = parser.add_mutually_exclusive_group()
    resume_group.add_argument(
        "--resume", type=Path, help="Initialize from a saved best model checkpoint"
    )
    resume_group.add_argument(
        "--resume-artifact", type=Path, help="Initialize from a verified artifact directory"
    )
    parser.add_argument(
        "--exact", action="store_true", help="Train and validate with integer-exact forward on CPU"
    )
    parser.add_argument(
        "--eval-test",
        action="store_true",
        help="Evaluate held-out test only for a final selected run",
    )
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--chunk-size", type=int, default=8)
    parser.add_argument("--epochs", type=int, default=50)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--learning-rate", type=float, default=0.001)
    parser.add_argument("--patience", type=int, default=10)
    parser.add_argument("--code-loss", type=float, default=0.0)
    parser.add_argument("--small", action="store_true", help="Use small dimensions for smoke tests")
    parser.add_argument("--no-fake-quant", action="store_true")
    args = parser.parse_args()
    if (
        args.epochs < 1
        or args.batch_size < 1
        or args.patience < 1
        or args.learning_rate <= 0
        or args.code_loss < 0
        or args.threads < 1
        or not 1 <= args.chunk_size <= 35
    ):
        parser.error("epochs, batch-size, patience and learning-rate must be positive")
    if args.exact and args.device != "cpu":
        parser.error("exact forward requires CPU")
    if args.device == "mps" and not torch.backends.mps.is_available():
        parser.error("MPS is unavailable")
    torch.set_num_threads(args.threads)
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    config = TorchConfig(
        chunk_size=args.chunk_size,
        fake_quant=not args.no_fake_quant,
    )
    if args.small:
        config = TorchConfig(
            chunk_size=args.chunk_size,
            enc_dim=16,
            enc_heads=2,
            enc_key=4,
            enc_value=4,
            enc_ff=32,
            dec_dim=24,
            dec_heads=2,
            dec_key=4,
            dec_value=2,
            dec_ff=48,
            fake_quant=not args.no_fake_quant,
        )
    resumed = None
    resume_hash = None
    artifact_manifest = None
    artifact_model = None
    if args.resume_artifact:
        artifact_model, artifact_manifest = restore_artifact(
            args.resume_artifact, device=args.device
        )
        config = artifact_model.config
    if args.resume:
        resume_bytes = args.resume.read_bytes()
        resume_hash = hashlib.sha256(resume_bytes).hexdigest()
        import io

        resumed = torch.load(io.BytesIO(resume_bytes), map_location="cpu", weights_only=True)
        config = TorchConfig(**resumed["config"])
    data, dataset_hashes = load_data(args.data, return_hashes=True)
    provenance = {
        "dataset_sha256": dataset_hashes,
        "training_args": {
            key: str(value) if isinstance(value, Path) else value
            for key, value in vars(args).items()
        },
        "resume_checkpoint_sha256": resume_hash,
        "resume_provenance": (
            resumed.get("provenance")
            if resumed is not None
            else artifact_manifest.get("training_provenance")
            if artifact_manifest
            else None
        ),
        "resume_artifact_manifest": artifact_manifest,
        "resume_artifact_manifest_sha256": (
            hashlib.sha256((args.resume_artifact / "manifest.json").read_bytes()).hexdigest()
            if args.resume_artifact
            else None
        ),
    }
    response_codes = (
        make_response_codes(data["train"], config.context_size, args.seed) if args.code_loss else {}
    )
    device = torch.device(args.device)
    base_model = (
        artifact_model if artifact_model is not None else TransformerModel(config).to(device)
    )
    if resumed is not None:
        base_model.load_state_dict(resumed["state_dict"])
    if args.exact:
        from src.llm.exact import ExactTransformer

        model = ExactTransformer(base_model)
    else:
        model = base_model
    optimizer = torch.optim.AdamW(model.parameters(), lr=args.learning_rate)
    args.output.mkdir(parents=True, exist_ok=True)
    checkpoint = args.output / "train-checkpoint.pt"
    best_score = (-1.0, float("-inf"))
    stale = 0
    history = []
    if args.resume or args.resume_artifact:
        baseline = evaluate(model, data["validation"], device, args.batch_size)
        baseline["teacher_forced_loss"] = teacher_forced_loss(
            model, data["validation"], device, args.batch_size
        )
        best_score = (baseline["macro_exact_match"], -baseline["teacher_forced_loss"])
        torch.save(
            {
                "config": asdict(config),
                "state_dict": base_model.state_dict(),
                "epoch": 0,
                "seed": args.seed,
                "provenance": provenance,
            },
            checkpoint,
        )
        print(json.dumps({"resume_baseline": baseline}), flush=True)
    for epoch in range(args.epochs):
        model.train()
        order = balanced_order(data["train"], random)
        total_loss = 0.0
        for start in range(0, len(order), args.batch_size):
            rows = [data["train"][index] for index in order[start : start + args.batch_size]]
            prompt, decoder, target = batch_tensors(rows, config, device)
            optimizer.zero_grad(set_to_none=True)
            logits, trits = model(prompt, decoder, return_trits=True)
            loss = F.cross_entropy(
                logits.reshape(-1, config.vocab), target.reshape(-1), ignore_index=PAD
            )
            if args.code_loss:
                code_targets = torch.tensor(
                    [response_codes[row["response"]] for row in rows],
                    dtype=trits.dtype,
                    device=device,
                )
                loss = loss + args.code_loss * F.mse_loss(trits, code_targets)
            loss.backward()
            optimizer.step()
            total_loss += loss.item() * len(rows)
        validation = evaluate(model, data["validation"], device, args.batch_size)
        validation["teacher_forced_loss"] = teacher_forced_loss(
            model, data["validation"], device, args.batch_size
        )
        entry = {
            "epoch": epoch + 1,
            "train_loss": total_loss / len(order),
            "validation": validation,
        }
        history.append(entry)
        print(json.dumps(entry), flush=True)
        score = (validation["macro_exact_match"], -validation["teacher_forced_loss"])
        if score > best_score:
            best_score = score
            stale = 0
            torch.save(
                {
                    "config": asdict(config),
                    "state_dict": base_model.state_dict(),
                    "epoch": epoch + 1,
                    "seed": args.seed,
                    "provenance": provenance,
                },
                checkpoint,
            )
        else:
            stale += 1
            if stale >= args.patience:
                break
    saved = torch.load(checkpoint, map_location=device, weights_only=True)
    base_model.load_state_dict(saved["state_dict"])
    metrics: dict[str, dict | None] = {
        split: evaluate(model, rows, device, args.batch_size)
        for split, rows in data.items()
        if split != "test" or args.eval_test
    }
    if not args.eval_test:
        metrics["test"] = None
    report = {
        "seed": args.seed,
        "provenance": provenance,
        "exact_forward": args.exact,
        "resumed_from": str(args.resume or args.resume_artifact)
        if (args.resume or args.resume_artifact)
        else None,
        "optimizer": "AdamW reinitialized at the requested learning rate on resume",
        "sampling": "uniform category then uniform response then uniform prompt with replacement; one draw per train row per epoch",
        "selection_metric": "validation macro_exact_match, then lower teacher-forced cross entropy",
        "code_loss_weight": args.code_loss,
        "code_assignment": "seeded unique ternary codes for distinct training responses only",
        "collision_definition": "state maps to more than one distinct expected response within the evaluated split",
        "exact_match_definition": "rendered text matches response, whether or not EOS was predicted; EOS is reported separately",
        "config": asdict(config),
        "best_epoch": saved["epoch"],
        "history": history,
        "splits": metrics,
    }
    (args.output / "metrics.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.retain_checkpoint:
        args.retain_checkpoint.parent.mkdir(parents=True, exist_ok=True)
        torch.save(saved, args.retain_checkpoint)
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
