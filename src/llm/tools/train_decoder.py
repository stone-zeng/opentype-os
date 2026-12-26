"""Train a binary-attention decoder on contexts from the frozen font encoder."""

import argparse
import json
import math
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from src import ROOT
from src.llm import tokenizer
from src.llm.artifacts import sha256
from src.llm.compact import (
    BOS_INDEX,
    CONTEXT_SIZE,
    DEC_HEADS,
    KEY_DIM,
    MAX_OUTPUT,
    READOUT_ROWS,
    CompactDecoder,
    CompactEncoder,
    context_ids,
    history_weights,
)
from src.llm.tools.distill import ste
from src.llm.tools.export import write_json, write_npz
from src.llm.tools.train import load_data, restore_artifact


def binary(x):
    return ste(x.tanh(), torch.where(x >= 0, 1.0, -1.0))


class BinaryDecoder(nn.Module):
    """Causal attention with a binary bottleneck before the residual FFN."""

    def __init__(self, model):
        super().__init__()
        if (
            model.config.dec_dim,
            model.config.dec_heads,
            model.config.dec_key,
            model.config.dec_value,
            model.config.dec_ff,
            model.config.context_size,
            model.config.max_output,
        ) != (384, 8, 4, 1, 1536, 6, 16):
            raise ValueError("unsupported decoder layout")
        self.embedding = nn.Parameter(
            torch.cat(
                (
                    model.decoder.trit_embedding.weight,
                    model.decoder.token_embedding.weight[1:2],
                    model.decoder.token_embedding.weight[tokenizer.FIRST :],
                )
            ).detach()
        )
        self.position = nn.Parameter(
            model.decoder.position_embedding.weight[CONTEXT_SIZE:-1].detach().clone()
        )
        self.q = nn.Linear(384, DEC_HEADS * KEY_DIM, bias=False)
        self.k = nn.Linear(384, DEC_HEADS * KEY_DIM, bias=False)
        self.v = nn.Linear(384, DEC_HEADS, bias=False)
        self.out = nn.Linear(DEC_HEADS, 384, bias=False)
        self.ff1 = nn.Linear(384, 1536)
        self.ff2 = nn.Linear(1536, 384)
        self.lm = nn.Linear(384, READOUT_ROWS)

    def projections(self):
        x = F.rms_norm(self.embedding, (384,))
        q = self.q(x[BOS_INDEX:])[None] + self.q(F.rms_norm(self.position, (384,)))[:, None]
        k = self.k(x).reshape(-1, DEC_HEADS, KEY_DIM)
        return (
            binary(q.reshape(MAX_OUTPUT, READOUT_ROWS, DEC_HEADS, KEY_DIM)),
            binary(k),
            binary(self.v(x)),
        )

    def logits(self, row, bits):
        x = self.embedding[BOS_INDEX + row] + self.out(bits)
        x = F.rms_norm(x, (384,))
        x = x + self.ff2(F.relu(self.ff1(x)))
        return self.lm(F.rms_norm(x, (384,)))

    def forward(self, sources, step, positions):
        queries, keys, values = self.projections()
        row = sources[torch.arange(len(step)), CONTEXT_SIZE + step] - BOS_INDEX
        scores = (queries[step, row][:, None] * keys[sources]).sum(-1)
        weights = torch.exp2(scores / math.sqrt(KEY_DIM)) * positions.unsqueeze(-1)
        summed = (weights * values[sources]).sum(1)
        bits = binary(3 * summed / weights.sum(1))
        return self.logits(row, bits)

    @torch.no_grad()
    def freeze(self):
        queries, keys, values = self.projections()
        bits = 2 * ((torch.arange(256)[:, None] >> torch.arange(DEC_HEADS)) & 1).float() - 1
        rows = torch.arange(READOUT_ROWS)[:, None]
        logits = self.logits(rows, bits)
        table = (logits.argmax(-1) + tokenizer.EOS).to(torch.uint8)
        return CompactDecoder(
            queries.to(torch.int8).numpy(),
            keys.to(torch.int8).numpy(),
            values.to(torch.int8).numpy(),
            table.numpy(),
        )


@dataclass(frozen=True)
class EvaluationData:
    """Rows with encoder outputs cached once, preserving prompt order."""

    rows: tuple[dict, ...]
    states: tuple[tuple[int, ...], ...]


def prepare_evaluation(encoder, rows):
    """Encode each distinct prompt once for repeated decoder evaluation."""
    rows = tuple(rows)
    if not rows:
        raise ValueError("evaluation rows must not be empty")
    cache = {}
    states = []
    for row in rows:
        prompt = row["prompt"]
        if prompt not in cache:
            cache[prompt] = tuple(int(value) for value in encoder.encode(prompt))
        states.append(cache[prompt])
    return EvaluationData(rows, tuple(states))


def evaluate_decoder(decoder: CompactDecoder, prepared: EvaluationData):
    """Evaluate frozen greedy generation once per distinct encoded state."""
    predictions = {state: decoder.generate(state) for state in dict.fromkeys(prepared.states)}
    collisions = defaultdict(Counter)
    by_category = defaultdict(list)
    by_answer = defaultdict(list)
    records = []
    for row, state in zip(prepared.rows, prepared.states, strict=True):
        answer = row["response"]
        predicted = predictions[state]
        exact = predicted == answer
        repeated = any(
            predicted[i : i + 3] == predicted[i + 3 : i + 6]
            for i in range(max(0, len(predicted) - 5))
        )
        record = (
            exact,
            predicted[:1] == answer[:1],
            len(predicted) < len(answer),
            repeated,
            len(predicted) < MAX_OUTPUT,
        )
        records.append(record)
        by_category[row["category"]].append(record)
        by_answer[answer].append(record)
        collisions[state][answer] += 1

    def summarize(items):
        count = len(items)
        return {
            "count": count,
            "correct": sum(item[0] for item in items),
            "exact_match": sum(item[0] for item in items) / count,
            "first_character_accuracy": sum(item[1] for item in items) / count,
            "premature_eos_rate": sum(item[2] for item in items) / count,
            "repeated_substring_rate": sum(item[3] for item in items) / count,
            "eos_rate": sum(item[4] for item in items) / count,
        }

    result = summarize(records)
    categories = {category: summarize(items) for category, items in sorted(by_category.items())}
    result.update(
        categories=categories,
        category_macro_exact_match=sum(item["exact_match"] for item in categories.values())
        / len(categories),
        answer_macro_exact_match=sum(
            sum(record[0] for record in items) / len(items) for items in by_answer.values()
        )
        / len(by_answer),
        zero_match_categories=[name for name, item in categories.items() if not item["correct"]],
        occupied_states=len(collisions),
        conflicting_states=sum(len(answers) > 1 for answers in collisions.values()),
        collision_upper_bound=sum(max(answers.values()) for answers in collisions.values())
        / len(records),
        unique_answers=len(by_answer),
        unique_predictions=len(set(predictions.values())),
    )
    return result


def selection_key(metrics, validation_ce):
    """Rank checkpoints by validation generation, then accuracy and cross-entropy."""
    return (
        (metrics["category_macro_exact_match"] + metrics["answer_macro_exact_match"]) / 2,
        metrics["exact_match"],
        metrics["first_character_accuracy"],
        -validation_ce,
    )


def training_weights(rows, *, sentence_normalize=False, first_weight=1.0):
    """Weight each retained position and normalize the dataset mean to one."""
    if not math.isfinite(first_weight) or first_weight <= 0:
        raise ValueError("first_weight must be finite and positive")
    weights = []
    for row in rows:
        length = min(len(tokenizer.encode(row["response"], MAX_OUTPUT)) + 1, MAX_OUTPUT)
        scale = 1 / (length - 1 + first_weight) if sentence_normalize else 1.0
        weights.extend(scale * (first_weight if step == 0 else 1) for step in range(length))
    if not weights:
        raise ValueError("training rows must not be empty")
    result = torch.tensor(weights, dtype=torch.float32)
    return result / result.mean()


def examples(prepared):
    """Teacher-forced prefixes, with masks excluding future input and padding."""
    histories, steps, positions, targets = [], [], [], []
    for item, state in zip(prepared.rows, prepared.states, strict=True):
        context = context_ids(state)
        answer = tokenizer.encode(item["response"], MAX_OUTPUT)
        history = [*context, BOS_INDEX]
        for t, token in enumerate(([*answer, tokenizer.EOS])[:MAX_OUTPUT]):
            padding = [0] * (MAX_OUTPUT - 1 - t)
            histories.append(history + padding)
            positions.append([*history_weights(t), *padding])
            targets.append(token - tokenizer.EOS)
            steps.append(t)
            history.append(BOS_INDEX + token - tokenizer.EOS)
    return tuple(torch.tensor(x, dtype=torch.long) for x in (histories, steps, positions, targets))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=ROOT / "assets/llm")
    parser.add_argument("--output", type=Path, default=ROOT / "build/llm/decoder.npz")
    parser.add_argument("--checkpoint", type=Path)
    parser.add_argument("--metrics", type=Path)
    parser.add_argument("--epochs", type=int, default=30)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--sentence-normalize", action="store_true")
    parser.add_argument("--first-weight", type=float, default=1.0)
    args = parser.parse_args()
    if args.epochs < 1:
        parser.error("--epochs must be positive")
    if not math.isfinite(args.first_weight) or args.first_weight <= 0:
        parser.error("--first-weight must be finite and positive")
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    torch.manual_seed(args.seed)
    model, _ = restore_artifact(args.directory)
    decoder = BinaryDecoder(model)
    encoder = CompactEncoder.load(args.directory)
    data, dataset_hashes = load_data(
        args.directory, return_hashes=True, splits=("train", "validation")
    )
    encoder_hash = sha256(args.directory / "encoder.npz")
    teacher_hash = sha256(args.directory / "model.npz")
    source_hash = sha256(Path(__file__))
    train_contexts = prepare_evaluation(encoder, data["train"])
    valid_contexts = prepare_evaluation(encoder, data["validation"])
    train = examples(train_contexts)
    valid = examples(valid_contexts)
    weights = training_weights(
        data["train"], sentence_normalize=args.sentence_normalize, first_weight=args.first_weight
    )
    opt = torch.optim.AdamW(decoder.parameters(), lr=0.001)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(opt, args.epochs)
    best = None
    for epoch in range(1, args.epochs + 1):
        decoder.train()
        for batch in torch.randperm(len(train[0])).split(512):
            inputs, step, pos, target = (x[batch] for x in train)
            losses = F.cross_entropy(decoder(inputs, step, pos), target, reduction="none")
            loss = (losses * weights[batch]).mean()
            opt.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(decoder.parameters(), 1.0)
            opt.step()
        schedule.step()
        decoder.eval()
        with torch.no_grad():
            logits = torch.cat(
                [decoder(*items) for items in zip(*(v.split(512) for v in valid[:3]), strict=True)]
            )
            metric = F.cross_entropy(logits, valid[-1]).item()
            token_accuracy = (logits.argmax(-1) == valid[-1]).float().mean().item()
            tables = decoder.freeze()
            metrics = evaluate_decoder(tables, valid_contexts)
            key = selection_key(metrics, metric)
            print(
                json.dumps(
                    {
                        "epoch": epoch,
                        "validation_ce": metric,
                        "token_accuracy": token_accuracy,
                        **metrics,
                    },
                    sort_keys=True,
                ),
                flush=True,
            )
            if best is None or key > best:
                best = key
                args.output.parent.mkdir(parents=True, exist_ok=True)
                write_npz(
                    args.output,
                    dict(
                        vars(tables),
                        version=np.array([1]),
                        encoder=np.array([encoder_hash]),
                        epoch=np.array([epoch]),
                        seed=np.array([args.seed]),
                    ),
                )
                if args.checkpoint:
                    args.checkpoint.parent.mkdir(parents=True, exist_ok=True)
                    torch.save(decoder.state_dict(), args.checkpoint)
                if args.metrics:
                    args.metrics.parent.mkdir(parents=True, exist_ok=True)
                    report = {
                        "epoch": epoch,
                        "seed": args.seed,
                        "epochs": args.epochs,
                        "sentence_normalize": args.sentence_normalize,
                        "first_weight": args.first_weight,
                        "validation_ce": metric,
                        "validation_token_accuracy": token_accuracy,
                        "selection_key": key,
                        "validation": metrics,
                        "training_script_sha256": source_hash,
                        "sha256": {
                            **dataset_hashes,
                            "encoder": encoder_hash,
                            "teacher": teacher_hash,
                            "decoder": sha256(args.output),
                        },
                    }
                    write_json(args.metrics, report)


if __name__ == "__main__":
    main()
