"""Train v2 compact models directly from train/validation dialogue data.

This trainer never opens the held-out test split. Its encoder rolls its own
quantized state across chunks, and its decoder freezes to the GSUB tables.
"""

import argparse
import copy
import json
import math
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TypedDict, cast

import numpy as np
import torch
from torch import nn
from torch.nn import functional as F

from src import ROOT
from src.llm import tokenizer
from src.llm.artifacts import sha256
from src.llm.compact import (
    ASCII_COUNT,
    BOS_INDEX,
    CHUNK_SIZE,
    CONTEXT_SIZE,
    DEC_HEADS,
    DEC_SOURCES,
    ENC_LEN,
    HEADS,
    KEY_DIM,
    MAX_OUTPUT,
    READOUT_ROWS,
    VALUE_DIM,
    CompactDecoder,
    CompactEncoder,
)


class Row(TypedDict):
    prompt: str
    response: str
    category: str
    family: str


def straight_through(raw: torch.Tensor, hard: torch.Tensor) -> torch.Tensor:
    return raw + (hard - raw).detach()


def binary(x: torch.Tensor) -> torch.Tensor:
    return straight_through(x.tanh(), torch.where(x >= 0, 1.0, -1.0))


def rounded(x: torch.Tensor, low: int, high: int) -> torch.Tensor:
    return straight_through(x.clamp(low, high), x.round().clamp(low, high))


def soft_trit_one_hot(raw: torch.Tensor, temperature: float = 1.0) -> torch.Tensor:
    """Return hard ternary one-hot values with smooth pre-quantization gradients."""
    if temperature <= 0 or not math.isfinite(temperature):
        raise ValueError("temperature must be finite and positive")
    logits = torch.stack((-raw, torch.zeros_like(raw), raw), dim=-1) / temperature
    soft = torch.softmax(logits, dim=-1)
    hard = F.one_hot(raw.detach().sign().long() + 1, 3).to(raw.dtype)
    return hard + soft - soft.detach()


def ternary(x: torch.Tensor) -> torch.Tensor:
    return straight_through(x.tanh(), x.sign())


class CompactEncoderNet(nn.Module):
    """Position-aware discrete encoder with an exact v2 table export."""

    def __init__(self, dim: int = 64) -> None:
        super().__init__()
        self.embed_char = nn.Embedding(ASCII_COUNT, dim)
        self.embed_pos = nn.Embedding(CHUNK_SIZE, dim)
        self.embed_ctx = nn.Embedding(3 * CONTEXT_SIZE, dim)
        self.q = nn.Linear(dim, HEADS * dim, bias=False)
        self.k = nn.Linear(dim, HEADS * dim, bias=False)
        self.v = nn.Linear(dim, HEADS * VALUE_DIM, bias=False)
        self.head_mlp = nn.ModuleList(
            nn.Sequential(
                nn.Linear(VALUE_DIM, dim),
                nn.GELU(),
                nn.Linear(dim, dim),
                nn.GELU(),
                nn.Linear(dim, CONTEXT_SIZE),
            )
            for _ in range(HEADS)
        )
        self.residual = nn.Linear(dim, CONTEXT_SIZE)
        self.dim = dim
        self.temperature = 1.0

    def key_values(self) -> tuple[torch.Tensor, torch.Tensor]:
        positions = self.embed_pos.weight[:, None, :]
        chars = self.embed_char.weight[None, :, :] + positions
        embeddings = torch.cat((self.embed_ctx.weight, chars.flatten(0, 1)))
        keys = self.k(embeddings).reshape(-1, HEADS, self.dim)
        values = binary(self.v(embeddings).reshape(-1, HEADS, VALUE_DIM))
        return keys, values

    def scores(self, query: torch.Tensor, keys: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        raw = (query.unsqueeze(1) * keys).sum(-1) / math.sqrt(self.dim)
        return raw, rounded(raw, -2, 1)

    def attention_weights(self, raw_scores: torch.Tensor) -> torch.Tensor:
        choices = raw_scores.new_tensor([-2.0, -1.0, 0.0, 1.0])
        soft = torch.softmax(
            -((raw_scores.unsqueeze(-1) - choices) ** 2) / self.temperature, dim=-1
        )
        hard_scores = raw_scores.round().clamp(-2, 1)
        hard = F.one_hot((hard_scores.detach().long() + 2).clamp(0, 3), 4).to(raw_scores.dtype)
        gates = straight_through(soft, hard)
        return gates @ raw_scores.new_tensor([0.0, 1.0, 2.0, 4.0])

    def project_heads(self, heads: torch.Tensor) -> torch.Tensor:
        return torch.stack(
            [module(heads[:, head]) for head, module in enumerate(self.head_mlp)], dim=1
        )

    def forward_with_raw(self, prompts: list[str]) -> tuple[torch.Tensor, torch.Tensor]:
        if not prompts:
            raise ValueError("prompts must not be empty")
        for prompt in prompts:
            tokenizer.encode(prompt, ENC_LEN)
        device = self.embed_char.weight.device
        state_raw = torch.zeros(len(prompts), CONTEXT_SIZE, device=device)
        keys, values = self.key_values()
        positions = torch.arange(CHUNK_SIZE, device=device)
        context_indices = torch.arange(3 * CONTEXT_SIZE, device=device)
        for start in range(0, ENC_LEN, CHUNK_SIZE):
            chunks = [p[start : start + CHUNK_SIZE] for p in prompts]
            active = torch.tensor([bool(chunk) for chunk in chunks], device=device)
            if not active.any():
                break
            tokens = torch.full((len(prompts), CHUNK_SIZE), -1, dtype=torch.long, device=device)
            for i, chunk in enumerate(chunks):
                if chunk:
                    tokens[i, -len(chunk) :] = torch.tensor(
                        [ord(char) - 32 for char in chunk], device=device
                    )
            query_ids = tokens[:, -1].clamp_min(0)
            query = self.q(self.embed_char(query_ids)).reshape(-1, HEADS, self.dim)
            # Quantize each possible context key before selecting it, preserving
            # the exact discrete table while gradients flow through student state.
            ctx_raw, _ = self.scores(query, keys[context_indices].unsqueeze(0))
            ctx_raw = ctx_raw.reshape(-1, CONTEXT_SIZE, 3, HEADS)
            membership = soft_trit_one_hot(state_raw, self.temperature)
            selected_raw = (ctx_raw * membership.unsqueeze(-1)).sum(2)
            ctx_values = values[: 3 * CONTEXT_SIZE].reshape(CONTEXT_SIZE, 3, HEADS, VALUE_DIM)
            selected_values = torch.einsum("bct,cthv->bchv", membership, ctx_values)
            token_ids = 3 * CONTEXT_SIZE + positions * ASCII_COUNT + tokens.clamp_min(0)
            token_raw, _ = self.scores(query, keys[token_ids])
            # The last character is always its own key, even for short chunks.
            token_raw = torch.cat((token_raw[:, :-1], token_raw[:, -1:].clamp_min(-1)), 1)
            token_values = values[token_ids]
            raw_scores = torch.cat((selected_raw, token_raw), dim=1)
            weights = self.attention_weights(raw_scores)
            valid = torch.cat((torch.ones_like(tokens[:, :CONTEXT_SIZE]), tokens >= 0), dim=1)
            weights = weights * valid.unsqueeze(-1)
            all_values = torch.cat((selected_values, token_values), dim=1)
            denominator = weights.sum(1).unsqueeze(-1).clamp_min(1.0)
            mean = (weights.unsqueeze(-1) * all_values).sum(1) / denominator
            head_raw = mean * 2
            heads = straight_through(head_raw, (head_raw + 0.5).floor().clamp(-1, 1))
            projected = rounded(self.project_heads(heads), -2, 2).sum(dim=1)
            projected = projected + rounded(self.residual(self.embed_char(query_ids)), -2, 2)
            next_state_raw = projected
            state_raw = torch.where(active.unsqueeze(-1), next_state_raw, state_raw)
        return state_raw.sign(), state_raw

    def forward(self, prompts: list[str]) -> torch.Tensor:
        return self.forward_with_raw(prompts)[0]

    @torch.no_grad()
    def freeze(self) -> CompactEncoder:
        keys, values = self.key_values()
        queries = self.q(self.embed_char.weight).reshape(ASCII_COUNT, HEADS, self.dim)
        _, scores = self.scores(queries, keys.unsqueeze(0))
        scores = scores.to(torch.int8)
        q = torch.arange(ASCII_COUNT, device=scores.device)
        last = 3 * CONTEXT_SIZE + (CHUNK_SIZE - 1) * ASCII_COUNT + q
        scores[q, last] = scores[q, last].clamp_min(-1)
        return CompactEncoder(
            scores.cpu().numpy(),
            values.to(torch.int8).cpu().numpy(),
            torch.stack(
                [
                    module(
                        (
                            (
                                torch.arange(3**VALUE_DIM, device=keys.device)[:, None]
                                // (3 ** torch.arange(VALUE_DIM, device=keys.device))
                            )
                            % 3
                            - 1
                        ).float()
                    )
                    for module in self.head_mlp
                ]
            )
            .clamp(-2, 2)
            .round()
            .to(torch.int8)
            .cpu()
            .numpy(),
            rounded(self.residual(self.embed_char.weight), -2, 2).to(torch.int8).cpu().numpy(),
            version=2,
        )


class BinaryDecoderNet(nn.Module):
    """Binary attention and trainable FFN readout, frozen into v2 tables."""

    def __init__(self, dim: int = 256) -> None:
        super().__init__()
        self.source_embedding = nn.Embedding(DEC_SOURCES, dim)
        self.row_embedding = nn.Embedding(READOUT_ROWS, dim)
        self.step_embedding = nn.Embedding(MAX_OUTPUT, dim)
        self.q = nn.Linear(dim, DEC_HEADS * KEY_DIM, bias=False)
        self.k = nn.Linear(dim, DEC_HEADS * KEY_DIM, bias=False)
        self.v = nn.Linear(dim, DEC_HEADS, bias=False)
        self.readout = nn.Sequential(
            nn.Linear(dim + DEC_HEADS, 384),
            nn.GELU(),
            nn.Linear(384, 384),
            nn.GELU(),
            nn.Linear(384, READOUT_ROWS),
        )

    def projections(self) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        source = self.source_embedding.weight
        keys = self.k(source).reshape(DEC_SOURCES, DEC_HEADS, KEY_DIM)
        values = self.v(source)
        queries = self.q(
            self.row_embedding.weight[None, :, :] + self.step_embedding.weight[:, None, :]
        ).reshape(MAX_OUTPUT, READOUT_ROWS, DEC_HEADS, KEY_DIM)
        return binary(queries), binary(keys), binary(values)

    def logits(self, rows: torch.Tensor, bits: torch.Tensor) -> torch.Tensor:
        row = self.row_embedding(rows)
        if row.ndim == 3 and row.shape[1] == 1 and bits.ndim == 2:
            row = row[:, 0, :]
        if row.ndim == bits.ndim == 2 and row.shape[0] != bits.shape[0]:
            row = row[:, None, :].expand(-1, bits.shape[0], -1)
            bits = bits[None, :, :].expand(row.shape[0], -1, -1)
        return self.readout(torch.cat((row, bits), dim=-1))

    def step(
        self, state_raw: torch.Tensor, history: torch.Tensor, step: int
    ) -> tuple[torch.Tensor, torch.Tensor]:
        if not isinstance(state_raw, torch.Tensor):
            state_raw = torch.as_tensor(
                state_raw,
                dtype=self.source_embedding.weight.dtype,
                device=self.source_embedding.weight.device,
            ).reshape(1, CONTEXT_SIZE)
        elif state_raw.ndim == 1:
            state_raw = state_raw.unsqueeze(0)
        history = history.to(device=state_raw.device, dtype=torch.long)
        batch = len(state_raw)
        queries, keys, values = self.projections()
        rows = history[:, -1]
        query = queries[step, rows]
        membership = soft_trit_one_hot(state_raw)
        context_keys = keys[:BOS_INDEX].reshape(CONTEXT_SIZE, 3, DEC_HEADS, KEY_DIM)
        context_values = values[:BOS_INDEX].reshape(CONTEXT_SIZE, 3, DEC_HEADS)
        ctx_keys = torch.einsum("bct,cthk->bchk", membership, context_keys)
        ctx_values = torch.einsum("bct,cth->bch", membership, context_values)
        hist_keys = keys[BOS_INDEX + history]
        hist_values = values[BOS_INDEX + history]
        all_keys = torch.cat((ctx_keys, hist_keys), dim=1)
        all_values = torch.cat((ctx_values, hist_values), dim=1)
        score = (query.unsqueeze(1) * all_keys).sum(-1)
        positions = [2] * CONTEXT_SIZE + ([1] if step == 0 else [1] * (step - 1) + [2, 4])
        weights = torch.exp2(2 + score / 2) * state_raw.new_tensor(positions).reshape(1, -1, 1)
        sums = (weights * all_values).sum(1)
        hard = torch.where(sums >= 0, 1.0, -1.0)
        bits = straight_through(torch.tanh(sums / 32), hard)
        return self.logits(rows, bits), sums.reshape(batch, DEC_HEADS)

    @torch.no_grad()
    def freeze(self) -> CompactDecoder:
        queries, keys, values = self.projections()
        device = self.source_embedding.weight.device
        bits = (
            2
            * (
                (
                    torch.arange(256, device=device)[:, None]
                    >> torch.arange(DEC_HEADS, device=device)
                )
                & 1
            ).float()
            - 1
        )
        rows = torch.arange(READOUT_ROWS, device=device)
        table = (self.logits(rows, bits).argmax(-1) + tokenizer.EOS).to(torch.uint8)
        return CompactDecoder(
            queries.to(torch.int8).cpu().numpy(),
            keys.to(torch.int8).cpu().numpy(),
            values.to(torch.int8).cpu().numpy(),
            table.cpu().numpy(),
            version=2,
        )


def load_rows(directory: Path, split: str) -> list[Row]:
    if split not in ("train", "validation"):
        raise ValueError("only train and validation may be loaded")
    rows: list[Row] = []
    with (directory / f"{split}.jsonl").open(encoding="utf-8") as source:
        for line in source:
            if line.strip():
                row = cast(Row, json.loads(line))
                tokenizer.encode(row["prompt"], ENC_LEN)
                tokenizer.encode(row["response"], MAX_OUTPUT)
                if not row["category"]:
                    raise ValueError("empty category")
                rows.append(row)
    if not rows:
        raise ValueError(f"empty {split} split")
    return rows


class BalancedSampler:
    """Draw categories, then answers within categories, then prompts uniformly."""

    def __init__(self, rows: list[Row], seed: int) -> None:
        grouped: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(list))
        for index, row in enumerate(rows):
            grouped[row["category"]][row["response"]].append(index)
        self.groups = [list(answers.values()) for answers in grouped.values()]
        self.rng = np.random.default_rng(seed)

    def sample(self, size: int) -> list[int]:
        indices = []
        for _ in range(size):
            category = self.groups[int(self.rng.integers(len(self.groups)))]
            answer = category[int(self.rng.integers(len(category)))]
            indices.append(answer[int(self.rng.integers(len(answer)))])
        return indices


def decoder_loss(
    decoder: BinaryDecoderNet,
    state_raw: torch.Tensor,
    rows: list[Row],
    first_weight: float,
    scheduled_sampling: float,
    balance_weight: float,
) -> torch.Tensor:
    device = state_raw.device
    targets = [tokenizer.encode(row["response"], MAX_OUTPUT) for row in rows]
    targets = [[*answer, tokenizer.EOS][:MAX_OUTPUT] for answer in targets]
    history = torch.zeros((len(rows), 1), dtype=torch.long, device=device)
    losses = torch.zeros(len(rows), device=device)
    normalizers = torch.zeros_like(losses)
    all_sums = []
    masks = []
    for step in range(max(map(len, targets))):
        logits, sums = decoder.step(state_raw, history, step)
        active = torch.tensor([step < len(answer) for answer in targets], device=device)
        token = torch.tensor(
            [answer[step] if step < len(answer) else tokenizer.EOS for answer in targets],
            device=device,
        )
        weight = first_weight if step == 0 else 1.0
        losses = (
            losses
            + F.cross_entropy(logits, token - tokenizer.EOS, reduction="none") * active * weight
        )
        normalizers = normalizers + active * weight
        all_sums.append(torch.tanh(sums / 32))
        masks.append(active)
        # EOS is not a valid history row. In that case keep the teacher token.
        predicted = logits.argmax(-1) + tokenizer.EOS
        sampled = (torch.rand(len(rows), device=device) < scheduled_sampling) & (
            predicted >= tokenizer.FIRST
        )
        next_token = torch.where(sampled, predicted, token)
        next_row = torch.where(next_token >= tokenizer.FIRST, next_token - tokenizer.EOS, 0)
        history = torch.cat((history, next_row[:, None]), dim=1)
    activations = torch.cat([value[mask] for value, mask in zip(all_sums, masks, strict=True)])
    first = all_sums[0]
    balance = first.mean(0).square().mean() + activations.mean(0).square().mean()
    spread = (1 - first.square().mean(0)).mean() + (1 - activations.square().mean(0)).mean()
    return (losses / normalizers).mean() + balance_weight * (balance + 0.1 * spread)


@dataclass(frozen=True)
class Metrics:
    count: int
    exact_match: float
    category_macro_exact_match: float
    answer_macro_exact_match: float
    first_character_accuracy: float
    zero_match_categories: list[str]
    unique_predictions: int
    premature_eos_rate: float
    repeated_substring_rate: float
    collision_upper_bound: float
    occupied_states: int
    decoder_teacher_forced_upper_bound: float
    step0_active_heads: int
    step0_head_activation_rates: list[float]
    step0_codes: int
    step0_first_characters: int


def collision_bound(states: list[tuple[int, ...]], rows: list[Row]) -> float:
    groups: dict[tuple[int, ...], Counter[str]] = defaultdict(Counter)
    for state, row in zip(states, rows, strict=True):
        groups[state][row["response"]] += 1
    return sum(max(counts.values()) for counts in groups.values()) / len(rows)


def evaluate(encoder: CompactEncoder, decoder: CompactDecoder, rows: list[Row]) -> Metrics:
    states = [tuple(map(int, encoder.encode(row["prompt"]))) for row in rows]
    predictions = {state: decoder.generate(state) for state in set(states)}
    category: dict[str, list[bool]] = defaultdict(list)
    answers: dict[str, list[bool]] = defaultdict(list)
    first = premature = repeated = 0
    collisions: dict[tuple[int, int], Counter[int]] = defaultdict(Counter)
    for state, row in zip(states, rows, strict=True):
        answer = row["response"]
        predicted = predictions[state]
        category[row["category"]].append(predicted == answer)
        answers[answer].append(predicted == answer)
        first += predicted[:1] == answer[:1]
        premature += len(predicted) < len(answer)
        repeated += any(
            predicted[i : i + 3] == predicted[i + 3 : i + 6] for i in range(len(predicted) - 5)
        )
        tokens = [*tokenizer.encode(answer, MAX_OUTPUT), tokenizer.EOS][:MAX_OUTPUT]
        for step, target in enumerate(tokens):
            prefix = answer[:step]
            result = decoder.step(state, prefix)
            row_id = 0 if not prefix else tokenizer.encode(prefix[-1], 1)[0] - tokenizer.EOS
            collisions[row_id, result.code][target] += 1
    first_steps = [decoder.step(tokenizer.state_trits(i), "") for i in range(3**CONTEXT_SIZE)]
    codes = {step.code for step in first_steps}
    rates = [
        sum((step.code >> head) & 1 for step in first_steps) / len(first_steps)
        for head in range(DEC_HEADS)
    ]
    outputs = {step.token for step in first_steps if step.token != tokenizer.EOS}
    n = len(rows)
    return Metrics(
        count=n,
        exact_match=sum(sum(items) for items in category.values()) / n,
        category_macro_exact_match=sum(sum(items) / len(items) for items in category.values())
        / len(category),
        answer_macro_exact_match=sum(sum(items) / len(items) for items in answers.values())
        / len(answers),
        first_character_accuracy=first / n,
        zero_match_categories=sorted(name for name, items in category.items() if not any(items)),
        unique_predictions=len(set(predictions.values())),
        premature_eos_rate=premature / n,
        repeated_substring_rate=repeated / n,
        collision_upper_bound=collision_bound(states, rows),
        occupied_states=len(set(states)),
        decoder_teacher_forced_upper_bound=sum(
            max(counts.values()) for counts in collisions.values()
        )
        / sum(sum(counts.values()) for counts in collisions.values()),
        step0_active_heads=sum(0 < rate < 1 for rate in rates),
        step0_head_activation_rates=rates,
        step0_codes=len(codes),
        step0_first_characters=len(outputs),
    )


def selection_key(metrics: Metrics) -> tuple[float, float, float]:
    return (
        (metrics.category_macro_exact_match + metrics.answer_macro_exact_match) / 2,
        metrics.exact_match,
        metrics.first_character_accuracy,
    )


def log_metrics(metrics: Metrics) -> dict[str, object]:
    return {
        "collision_upper_bound": metrics.collision_upper_bound,
        "exact_match": metrics.exact_match,
        "category_macro_exact_match": metrics.category_macro_exact_match,
        "answer_macro_exact_match": metrics.answer_macro_exact_match,
        "step0_codes": metrics.step0_codes,
        "step0_first_characters": metrics.step0_first_characters,
    }


def calibrate_readout(
    encoder: CompactEncoder, decoder: CompactDecoder, rows: list[Row], prior: int = 1
) -> CompactDecoder:
    """Regularized majority vote for observed training (previous row, code) cells."""
    counts: dict[tuple[int, int], Counter[int]] = defaultdict(Counter)
    for row in rows:
        state = encoder.encode(row["prompt"])
        answer = row["response"]
        for step, token in enumerate(
            [*tokenizer.encode(answer, MAX_OUTPUT), tokenizer.EOS][:MAX_OUTPUT]
        ):
            prefix = answer[:step]
            code = decoder.step(state, prefix).code
            previous = 0 if not prefix else tokenizer.encode(prefix[-1], 1)[0] - tokenizer.EOS
            counts[previous, code][token] += 1
    table = decoder.readout.copy()
    for (previous, code), votes in counts.items():
        votes[int(table[previous, code])] += prior
        table[previous, code] = max(
            votes, key=lambda token: (votes[token], token == int(table[previous, code]))
        )
    return CompactDecoder(decoder.queries, decoder.keys, decoder.values, table, version=2)


@dataclass(frozen=True)
class Config:
    stage1_epochs: int = 3
    stage2_epochs: int = 3
    stage3_epochs: int = 3
    batch_size: int = 64
    steps_per_epoch: int = 0
    learning_rate: float = 0.001
    first_weight: float = 2.0
    trit_balance: float = 0.1
    bit_balance: float = 0.1
    scheduled_sampling: float = 0.2
    seed: int = 42
    calibrate_readout: bool = False


def train(
    train_rows: list[Row],
    validation_rows: list[Row],
    config: Config,
    *,
    verbose: bool = True,
    log_name: str | None = None,
) -> tuple[CompactEncoder, CompactDecoder, dict[str, object]]:
    if not train_rows or not validation_rows:
        raise ValueError("train and validation must not be empty")
    if min(config.stage1_epochs, config.stage2_epochs, config.stage3_epochs, config.batch_size) < 1:
        raise ValueError("each stage and batch size must be positive")
    if config.steps_per_epoch < 0 or config.learning_rate <= 0 or config.first_weight <= 0:
        raise ValueError("invalid training hyperparameters")
    if not 0 <= config.scheduled_sampling <= 1 or min(config.trit_balance, config.bit_balance) < 0:
        raise ValueError("invalid regularization or scheduled sampling")
    torch.manual_seed(config.seed)
    sampler = BalancedSampler(train_rows, config.seed)
    encoder = CompactEncoderNet()
    decoder = BinaryDecoderNet()
    answer_ids = {
        answer: index
        for index, answer in enumerate(sorted({row["response"] for row in train_rows}))
    }
    classifier = nn.Sequential(
        nn.Linear(3 * CONTEXT_SIZE, 256),
        nn.GELU(),
        nn.Linear(256, 256),
        nn.GELU(),
        nn.Linear(256, len(answer_ids)),
    )
    steps = config.steps_per_epoch or max(1, math.ceil(len(train_rows) / config.batch_size))
    history: list[dict[str, object]] = []
    stage1_best = -1.0
    stage1_state = copy.deepcopy(encoder.state_dict())
    optimizer = torch.optim.AdamW(
        [*encoder.parameters(), *classifier.parameters()], lr=config.learning_rate
    )
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(
        optimizer, T_max=config.stage1_epochs, eta_min=0.0
    )
    for epoch in range(config.stage1_epochs):
        encoder.train()
        losses = []
        for _ in range(steps):
            batch = [train_rows[i] for i in sampler.sample(config.batch_size)]
            _, state_raw = encoder.forward_with_raw([row["prompt"] for row in batch])
            classifier_input = soft_trit_one_hot(state_raw).flatten(1)
            target = torch.tensor([answer_ids[row["response"]] for row in batch])
            probabilities = soft_trit_one_hot(state_raw)
            balance = (probabilities.mean(0) - 1 / 3).square().mean()
            loss = (
                F.cross_entropy(classifier(classifier_input), target)
                + config.trit_balance * balance
            )
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(encoder.parameters(), 1.0)
            optimizer.step()
            losses.append(float(loss.detach()))
        frozen = encoder.freeze()
        train_metrics = evaluate(frozen, decoder.freeze(), train_rows)
        validation_metrics = evaluate(frozen, decoder.freeze(), validation_rows)
        history.append(
            {
                "stage": 1,
                "epoch": epoch + 1,
                "loss": sum(losses) / len(losses),
                "learning_rate": optimizer.param_groups[0]["lr"],
                "train": log_metrics(train_metrics),
                "validation": log_metrics(validation_metrics),
                "occupied_states": validation_metrics.occupied_states,
            }
        )
        scheduler.step()
        if validation_metrics.collision_upper_bound > stage1_best:
            stage1_best = validation_metrics.collision_upper_bound
            stage1_state = copy.deepcopy(encoder.state_dict())
        if verbose:
            record = dict(history[-1])
            if log_name is not None:
                record["sweep"] = log_name
            print(json.dumps(record, sort_keys=True), flush=True)
    encoder.load_state_dict(stage1_state)
    best_key: tuple[float, float, float] | None = None
    best_encoder = encoder.freeze()
    best_decoder = decoder.freeze()
    best_metrics = evaluate(best_encoder, best_decoder, validation_rows)
    best_stage = 2
    best_epoch = 0
    best_encoder_state = copy.deepcopy(encoder.state_dict())
    best_decoder_state = copy.deepcopy(decoder.state_dict())
    for stage, epochs in ((2, config.stage2_epochs), (3, config.stage3_epochs)):
        if stage == 3:
            encoder.load_state_dict(best_encoder_state)
            decoder.load_state_dict(best_decoder_state)
        parameters = [*decoder.parameters()] + ([*encoder.parameters()] if stage == 2 else [])
        optimizer = torch.optim.AdamW(parameters, lr=config.learning_rate)
        scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=epochs, eta_min=0.0)
        for epoch in range(epochs):
            encoder.train(stage == 2)
            decoder.train()
            encoder.temperature = max(0.25, 1.0 - 0.75 * epoch / max(epochs - 1, 1))
            probability = config.scheduled_sampling * (epoch + 1) / epochs
            losses = []
            for _ in range(steps):
                batch = [train_rows[i] for i in sampler.sample(config.batch_size)]
                if stage == 2:
                    _, state_raw = encoder.forward_with_raw([row["prompt"] for row in batch])
                else:
                    with torch.no_grad():
                        _, state_raw = encoder.forward_with_raw([row["prompt"] for row in batch])
                loss = decoder_loss(
                    decoder, state_raw, batch, config.first_weight, probability, config.bit_balance
                )
                optimizer.zero_grad(set_to_none=True)
                loss.backward()
                nn.utils.clip_grad_norm_(parameters, 1.0)
                optimizer.step()
                losses.append(float(loss.detach()))
            candidate_encoder, candidate_decoder = encoder.freeze(), decoder.freeze()
            train_metrics = evaluate(candidate_encoder, candidate_decoder, train_rows)
            metrics = evaluate(candidate_encoder, candidate_decoder, validation_rows)
            history.append(
                {
                    "stage": stage,
                    "epoch": epoch + 1,
                    "loss": sum(losses) / len(losses),
                    "learning_rate": optimizer.param_groups[0]["lr"],
                    "train": log_metrics(train_metrics),
                    "validation": log_metrics(metrics),
                }
            )
            scheduler.step()
            key = selection_key(metrics)
            if best_key is None or key > best_key:
                best_key, best_metrics = key, metrics
                best_encoder, best_decoder = candidate_encoder, candidate_decoder
                best_encoder_state = copy.deepcopy(encoder.state_dict())
                best_decoder_state = copy.deepcopy(decoder.state_dict())
                best_stage, best_epoch = stage, epoch + 1
            if verbose:
                record = dict(history[-1])
                if log_name is not None:
                    record["sweep"] = log_name
                print(json.dumps(record, sort_keys=True), flush=True)
    calibrated = False
    if config.calibrate_readout:
        candidate = calibrate_readout(best_encoder, best_decoder, train_rows)
        train_metrics = evaluate(best_encoder, candidate, train_rows)
        metrics = evaluate(best_encoder, candidate, validation_rows)
        history.append(
            {
                "stage": "calibration",
                "train": log_metrics(train_metrics),
                "validation": log_metrics(metrics),
            }
        )
        if verbose:
            record = dict(history[-1])
            if log_name is not None:
                record["sweep"] = log_name
            print(json.dumps(record, sort_keys=True), flush=True)
        if selection_key(metrics) > selection_key(best_metrics):
            best_decoder, best_metrics, calibrated = candidate, metrics, True
    report: dict[str, object] = {
        "config": asdict(config),
        "best_stage": best_stage,
        "best_epoch": best_epoch,
        "calibrated": calibrated,
        "validation": asdict(best_metrics),
        "history": history,
    }
    return best_encoder, best_decoder, report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=ROOT / "assets/llm")
    parser.add_argument("--output", type=Path, default=ROOT / "build/llm/compact")
    parser.add_argument("--stage1-epochs", type=int, default=3)
    parser.add_argument("--stage2-epochs", type=int, default=3)
    parser.add_argument("--stage3-epochs", type=int, default=3)
    parser.add_argument("--batch-size", type=int, default=64)
    parser.add_argument("--steps-per-epoch", type=int, default=0)
    parser.add_argument("--learning-rate", type=float, default=0.001)
    parser.add_argument("--first-weight", type=float, default=2.0)
    parser.add_argument("--trit-balance", type=float, default=0.1)
    parser.add_argument("--bit-balance", type=float, default=0.1)
    parser.add_argument("--scheduled-sampling", type=float, default=0.2)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--calibrate-readout", action="store_true")
    args = parser.parse_args()
    torch.set_num_threads(1)
    torch.use_deterministic_algorithms(True)
    train_rows = load_rows(args.directory, "train")
    validation_rows = load_rows(args.directory, "validation")
    config = Config(
        stage1_epochs=args.stage1_epochs,
        stage2_epochs=args.stage2_epochs,
        stage3_epochs=args.stage3_epochs,
        batch_size=args.batch_size,
        steps_per_epoch=args.steps_per_epoch,
        learning_rate=args.learning_rate,
        first_weight=args.first_weight,
        trit_balance=args.trit_balance,
        bit_balance=args.bit_balance,
        scheduled_sampling=args.scheduled_sampling,
        seed=args.seed,
        calibrate_readout=args.calibrate_readout,
    )
    encoder, decoder, report = train(train_rows, validation_rows, config)
    args.output.mkdir(parents=True, exist_ok=True)
    encoder_path = args.output / "encoder.npz"
    decoder_path = args.output / "decoder.npz"
    np.savez_compressed(
        encoder_path,
        version=np.array([2]),
        scores=encoder.scores,
        values=encoder.values,
        projection=encoder.projection,
        residual=encoder.residual,
    )
    np.savez_compressed(
        decoder_path,
        version=np.array([2]),
        encoder=np.array([sha256(encoder_path)]),
        queries=decoder.queries,
        keys=decoder.keys,
        values=decoder.values,
        readout=decoder.readout,
    )
    report["sha256"] = {
        "train": sha256(args.directory / "train.jsonl"),
        "validation": sha256(args.directory / "validation.jsonl"),
        "encoder": sha256(encoder_path),
        "decoder": sha256(decoder_path),
        "trainer": sha256(Path(__file__)),
    }
    (args.output / "report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(
        json.dumps({"output": str(args.output), "validation": report["validation"]}, sort_keys=True)
    )


if __name__ == "__main__":
    main()
