"""Train and export the integer version-three language model."""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from itertools import pairwise
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypedDict, cast

import numpy as np
from numpy.typing import NDArray

if TYPE_CHECKING:
    import torch
    from torch import Tensor, nn
    from torch.nn import functional as F
else:
    Tensor = Any
    F = Any
    nn = Any

from src import ROOT
from src.llm.artifacts import sha256
from src.llm.v3 import ENC_LEN, MAX_OUTPUT, BigramEncoder, BilinearSubwordDecoder


def _torch_module() -> Any:
    """Load Torch lazily."""
    import importlib

    try:
        torch_module = importlib.import_module("torch")
    except Exception as exc:
        raise RuntimeError(f"PyTorch unavailable: {exc}") from exc
    globals()["torch"] = torch_module
    globals()["nn"] = torch_module.nn
    globals()["F"] = importlib.import_module("torch.nn.functional")
    return torch_module


class DataRow(TypedDict):
    """One language-model dataset row."""

    prompt: str
    response: str
    category: str
    family: str


@dataclass(frozen=True)
class TrainingConfig:
    """Configuration shared by the public trainer and command-line entry point."""

    channels: int = 20
    heads: int = 9
    key_dim: int = 4
    vocab_size: int = 160
    max_tok_len: int = 6
    min_bg_freq: int = 2
    weight_bound: int = 3
    enc_epochs: int = 400
    dec_epochs: int = 300
    enc_lr: float = 0.08
    dec_lr: float = 0.04
    readout_lr: float = 0.08
    step0_weight: float = 3.0
    bit_flip_prob: float = 0.05
    bigram_dropout: float = 0.15
    oracle_mix: float = 0.20
    ss_max: float = 0.30
    bit_balance_weight: float = 0.15
    decorr_weight: float = 0.10
    eval_every: int = 10
    seed: int = 42
    device: str = "cpu"
    mode: str = "progressive"
    seen_diag: bool = False
    seen_family_holdout: float = 0.0


@dataclass(frozen=True)
class AnswerCodebook:
    """SVD-derived binary answer targets and their deterministic projection."""

    answers: tuple[str, ...]
    codes: NDArray[np.uint8]
    by_answer: Mapping[str, NDArray[np.uint8]]
    idf: NDArray[np.float64]
    right_vectors: NDArray[np.float64]
    singular_values: NDArray[np.float64]
    medians: NDArray[np.float64]
    feature_count: int

    def code_for(self, answer: str) -> NDArray[np.uint8]:
        """Return a code for a known answer or project an unseen answer."""
        known = self.by_answer.get(answer)
        if known is not None:
            return known.copy()
        profile = _answer_profile(answer, self.feature_count)
        profile *= self.idf
        columns = profile @ self.right_vectors.T
        scales = np.where(self.singular_values > 1e-12, self.singular_values, 1.0)
        scores = columns / scales
        if scores.shape[0] < len(self.medians):
            scores = np.pad(scores, (0, len(self.medians) - scores.shape[0]))
        return (scores[: len(self.medians)] > self.medians).astype(np.uint8)


@dataclass(frozen=True)
class EncoderTrainingResult:
    """Frozen encoder plus the data used to train the decoder."""

    model: BigramEncoder
    codebook: AnswerCodebook
    sequences: NDArray[np.int64]
    answer_codes: NDArray[np.uint8]
    training_metrics: dict[str, object]


def _load_rows(path: str | Path) -> list[DataRow]:
    rows: list[DataRow] = []
    for line_number, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        value = cast(dict[str, object], json.loads(line))
        required = ("prompt", "response", "category")
        if any(not isinstance(value.get(name), str) for name in required):
            raise ValueError(f"invalid dataset row at line {line_number}")
        rows.append(
            DataRow(
                prompt=cast(str, value["prompt"]),
                response=cast(str, value["response"]),
                category=cast(str, value["category"]),
                family=cast(str, value.get("family", value["prompt"])),
            )
        )
    if not rows:
        raise ValueError(f"empty dataset: {path}")
    return rows


def _validate_probability(name: str, value: float) -> None:
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"{name} must be in [0, 1]")


def build_constrained_bpe(
    responses: Sequence[str], vocab_size: int = 160, max_tok_len: int = 5
) -> tuple[str, ...]:
    """Build a deterministic, lossless BPE vocabulary with response-token guards."""
    if not responses or vocab_size < 1 or max_tok_len < 1:
        raise ValueError("responses, vocab_size, and max_tok_len must be positive")
    forbidden = {response for response in responses if len(response) >= 5}
    vocabulary = sorted({character for response in responses for character in response})
    if not vocabulary or len(vocabulary) > vocab_size:
        raise ValueError("vocab_size is too small for the response alphabet")
    tokenized = [list(response) for response in responses]
    while len(vocabulary) < vocab_size:
        counts: Counter[tuple[str, str]] = Counter()
        for pieces in tokenized:
            counts.update(pairwise(pieces))
        candidates = [
            (count, pair)
            for pair, count in counts.items()
            if count >= 2
            and len(pair[0] + pair[1]) <= max_tok_len
            and pair[0] + pair[1] not in forbidden
        ]
        if not candidates:
            break
        _, pair = max(candidates, key=lambda item: (item[0], -len(item[1][0]), item[1]))
        merged = pair[0] + pair[1]
        vocabulary.append(merged)
        for index, pieces in enumerate(tokenized):
            replacement: list[str] = []
            cursor = 0
            while cursor < len(pieces):
                if cursor + 1 < len(pieces) and (pieces[cursor], pieces[cursor + 1]) == pair:
                    replacement.append(merged)
                    cursor += 2
                else:
                    replacement.append(pieces[cursor])
                    cursor += 1
            tokenized[index] = replacement
    for response in responses:
        tokens = tokenize_response(response, vocabulary)
        if "".join(vocabulary[token - 1] for token in tokens) != response:
            raise AssertionError("constrained BPE failed its lossless roundtrip")
    if any(len(token) > max_tok_len for token in vocabulary):
        raise AssertionError("constrained BPE produced an overlong token")
    if any(token in forbidden for token in vocabulary):
        raise AssertionError("constrained BPE produced a forbidden complete response")
    return tuple(vocabulary)


def tokenize_response(response: str, vocab: Sequence[str]) -> list[int]:
    """Segment a response exactly using the supplied vocabulary, returning one-based IDs."""
    if any(not token for token in vocab):
        raise ValueError("vocabulary tokens must be nonempty")
    best_count = [math.inf] * (len(response) + 1)
    best_tokens: list[list[int] | None] = [None] * (len(response) + 1)
    best_count[len(response)] = 0
    best_tokens[len(response)] = []
    indexed = sorted(enumerate(vocab, 1), key=lambda item: (-len(item[1]), item[0]))
    for offset in range(len(response) - 1, -1, -1):
        for token_id, token in indexed:
            end = offset + len(token)
            if end <= len(response) and response.startswith(token, offset):
                suffix = best_tokens[end]
                if suffix is None:
                    continue
                candidate_count = 1 + best_count[end]
                candidate = [token_id, *suffix]
                current = best_tokens[offset]
                if current is None or (candidate_count, tuple(candidate)) < (
                    best_count[offset],
                    tuple(current),
                ):
                    best_count[offset] = candidate_count
                    best_tokens[offset] = candidate
    if best_tokens[0] is None:
        raise ValueError("response cannot be represented by vocabulary")
    return best_tokens[0]


def _pair_classes(text: str) -> list[tuple[int, int]]:
    classes = [BigramEncoder.fold(character) for character in text[:ENC_LEN]]
    return list(zip((0, *classes), (*classes, 0), strict=True))


def _build_bigram_table(
    rows: Sequence[DataRow], min_bg_freq: int
) -> tuple[NDArray[np.uint16], dict[tuple[int, int], int]]:
    if min_bg_freq < 1:
        raise ValueError("min_bg_freq must be positive")
    counts: Counter[tuple[int, int]] = Counter()
    for row in rows:
        counts.update(_pair_classes(row["prompt"]))
    frequent = sorted(
        (pair for pair, count in counts.items() if count >= min_bg_freq),
        key=lambda pair: (-counts[pair], pair),
    )
    table = np.zeros((49, 49), dtype=np.uint16)
    assignments = {pair: index for index, pair in enumerate(frequent, 1)}
    for pair, cluster in assignments.items():
        table[pair] = cluster
    return table, assignments


def _sequences(rows: Sequence[DataRow], table: NDArray[np.uint16]) -> NDArray[np.int64]:
    values = [
        [int(table[previous, current]) for previous, current in _pair_classes(row["prompt"])]
        for row in rows
    ]
    length = max(map(len, values), default=1)
    if length > ENC_LEN + 1:
        raise ValueError("prompt sequence exceeds the encoder limit")
    result = np.zeros((len(rows), length), dtype=np.int64)
    for index, sequence in enumerate(values):
        result[index, : len(sequence)] = sequence
    return result


def _answer_profile(answer: str, feature_count: int = 49 * 49) -> NDArray[np.float64]:
    profile = np.zeros(feature_count, dtype=np.float64)
    for previous, current in _pair_classes(answer):
        profile[previous * 49 + current] += 1.0
    if profile.sum():
        profile /= profile.sum()
    return profile


def _balanced_binary_columns(
    scores: NDArray[np.float64],
) -> tuple[NDArray[np.uint8], NDArray[np.float64]]:
    count, width = scores.shape
    codes = np.zeros((count, width), dtype=np.uint8)
    medians = np.median(scores, axis=0) if width else np.empty(0, dtype=np.float64)
    for column in range(width):
        values = scores[:, column]
        bits = values > medians[column]
        if (
            bits.sum() == 0
            or bits.sum() == count
            or min(int(bits.sum()), count - int(bits.sum())) < count // 4
        ):
            order = np.argsort(values, kind="stable")
            bits = np.zeros(count, dtype=bool)
            bits[order[count // 2 :]] = True
        codes[:, column] = bits.astype(np.uint8)
    return codes, medians


def _build_answer_codebook(rows: Sequence[DataRow], channels: int) -> AnswerCodebook:
    answers = tuple(sorted({row["response"] for row in rows}))
    answer_index = {answer: index for index, answer in enumerate(answers)}
    profiles = np.zeros((len(answers), 49 * 49), dtype=np.float64)
    for row in rows:
        idx = answer_index[row["response"]]
        for previous, current in _pair_classes(row["prompt"]):
            profiles[idx, previous * 49 + current] += 1.0
    row_sums = profiles.sum(axis=1, keepdims=True)
    profiles = np.divide(profiles, np.maximum(row_sums, 1.0))
    document_frequency = (profiles > 0).sum(axis=0)
    idf = np.log((1.0 + len(answers)) / (1.0 + document_frequency)) + 1.0
    weighted = profiles * idf
    norms = np.linalg.norm(weighted, axis=1, keepdims=True)
    weighted = np.divide(weighted, np.maximum(norms, 1e-12))
    left_vectors, singular_values, right_vectors = np.linalg.svd(weighted, full_matrices=False)
    latent = left_vectors
    if latent.shape[1] < channels:
        latent = np.pad(latent, ((0, 0), (0, channels - latent.shape[1])))
    codes, medians = _balanced_binary_columns(latent[:, :channels])
    by_answer = {answer: codes[index].copy() for index, answer in enumerate(answers)}
    return AnswerCodebook(
        answers,
        codes,
        by_answer,
        idf,
        right_vectors,
        singular_values,
        medians,
        49 * 49,
    )


def _ste_clamp(values: Tensor, low: float, high: float) -> Tensor:
    clipped = values.clamp(low, high)
    return values + (clipped - values).detach()


def _ste_round_clamp(values: Tensor, low: float, high: float) -> Tensor:
    rounded = values.clamp(low, high).round()
    return values + (rounded - values).detach()


def _train_encoder_numpy(rows: Sequence[DataRow], config: TrainingConfig) -> EncoderTrainingResult:
    table, assignments = _build_bigram_table(rows, config.min_bg_freq)
    sequences = _sequences(rows, table)
    codebook = _build_answer_codebook(rows, config.channels)
    answer_codes = np.stack([codebook.code_for(row["response"]) for row in rows])
    clusters = len(assignments) + 1
    proportions = answer_codes.mean(axis=0)
    bias = np.where(proportions >= 0.5, 1, -1).astype(np.int8)
    weights = np.zeros((clusters, config.channels), dtype=np.int8)
    model = BigramEncoder(table, weights, bias)
    return EncoderTrainingResult(
        model, codebook, sequences, answer_codes, _evaluate_encoder(model, rows, codebook)
    )


def _train_encoder(
    rows: Sequence[DataRow], config: TrainingConfig, device: torch.device | str
) -> EncoderTrainingResult:
    try:
        torch_module = _torch_module()
    except RuntimeError:
        return _train_encoder_numpy(rows, config)
    torch = torch_module
    table, assignments = _build_bigram_table(rows, config.min_bg_freq)
    sequences = _sequences(rows, table)
    codebook = _build_answer_codebook(rows, config.channels)
    answer_codes = np.stack([codebook.code_for(row["response"]) for row in rows])
    clusters = len(assignments) + 1
    sequence_tensor = torch.as_tensor(sequences, dtype=torch.long, device=device)
    target_tensor = torch.as_tensor(answer_codes, dtype=torch.float32, device=device)
    category_counts = Counter(row["category"] for row in rows)
    answer_counts = Counter(row["response"] for row in rows)
    sample_weights = torch.tensor(
        [
            1.0 / math.sqrt(category_counts[row["category"]] * answer_counts[row["response"]])
            for row in rows
        ],
        dtype=torch.float32,
        device=device,
    )
    sample_weights /= sample_weights.mean()
    generator = torch.Generator(device=device).manual_seed(config.seed)
    weights = nn.Parameter(
        torch.randn((clusters, config.channels), generator=generator, device=device) * 0.35
    )
    bias = nn.Parameter(torch.zeros(config.channels, device=device))
    with torch.no_grad():
        weights[0].zero_()
        proportions = target_tensor.mean(0).clamp(0.05, 0.95)
        bias.copy_(torch.logit(proportions).clamp(-4, 4))
    optimizer = torch.optim.Adam((weights, bias), lr=config.enc_lr)
    epochs = max(config.enc_epochs, 1)
    for epoch in range(epochs):
        with torch.no_grad():
            weights[0].zero_()
        quantized_weights = _ste_round_clamp(
            weights, -min(config.weight_bound, 3), min(config.weight_bound, 3)
        )
        quantized_bias = _ste_round_clamp(bias, -16, 16)
        accumulator = quantized_bias.expand(len(rows), -1)
        for step in range(sequences.shape[1]):
            accumulator = _ste_clamp(
                accumulator + quantized_weights[sequence_tensor[:, step]], -32, 31
            )
        temperature = 1.0 + 0.5 * (1.0 - epoch / max(epochs - 1, 1))
        bce = F.binary_cross_entropy_with_logits(
            accumulator / temperature, target_tensor, reduction="none"
        )
        loss = (bce.mean(1) * sample_weights).mean()
        balance = (torch.sigmoid(accumulator).mean(0) - 0.5).square().mean()
        loss = loss + 0.002 * weights.abs().mean() + 0.08 * balance
        optimizer.zero_grad(set_to_none=True)
        loss.backward()
        optimizer.step()
    with torch.no_grad():
        weights[0].zero_()
        weights_int = weights.clamp(
            -min(config.weight_bound, 3), min(config.weight_bound, 3)
        ).round()
        bias_int = bias.clamp(-16, 16).round()
    model = BigramEncoder(
        table,
        weights_int.detach().cpu().numpy().astype(np.int8),
        bias_int.detach().cpu().numpy().astype(np.int8),
    )
    metrics = _evaluate_encoder(model, rows, codebook)
    return EncoderTrainingResult(model, codebook, sequences, answer_codes, metrics)


def _evaluate_encoder(
    encoder: BigramEncoder, rows: Sequence[DataRow], codebook: AnswerCodebook
) -> dict[str, object]:
    states = [tuple(int(value) for value in encoder.encode(row["prompt"])) for row in rows]
    targets = [codebook.code_for(row["response"]) for row in rows]
    bit_accuracy = float(
        np.mean([np.mean(state == target) for state, target in zip(states, targets, strict=True)])
    )
    train_codes = codebook.codes.astype(np.int16)
    answer_predictions: list[str] = []
    category_by_answer: dict[str, Counter[str]] = defaultdict(Counter)
    for row in rows:
        category_by_answer[row["response"]][row["category"]] += 1
    for state in states:
        distances = np.abs(train_codes - np.asarray(state, dtype=np.int16)).sum(axis=1)
        nearest = int(np.flatnonzero(distances == distances.min())[0])
        answer = codebook.answers[nearest]
        answer_predictions.append(answer)
    correct_by_category: dict[str, list[bool]] = defaultdict(list)
    collisions: dict[tuple[int, ...], Counter[str]] = defaultdict(Counter)
    for state, row, prediction in zip(states, rows, answer_predictions, strict=True):
        correct_by_category[row["category"]].append(prediction == row["response"])
        collisions[state][row["response"]] += 1
    category_macro = sum(
        sum(values) / len(values) for values in correct_by_category.values()
    ) / len(correct_by_category)
    zero_hit = sorted(
        category for category, values in correct_by_category.items() if not any(values)
    )
    collision_upper = sum(max(counts.values()) for counts in collisions.values()) / len(rows)
    return {
        "count": len(rows),
        "bit_accuracy": bit_accuracy,
        "hamming_nn_answer_em": sum(
            prediction == row["response"]
            for prediction, row in zip(answer_predictions, rows, strict=True)
        )
        / len(rows),
        "category_macro_em": category_macro,
        "zero_hit_categories": zero_hit,
        "unique_codes": len(set(states)),
        "collision_upper_bound": collision_upper,
    }


def _split_seen_rows(
    rows: Sequence[DataRow], fraction: float
) -> tuple[list[DataRow], list[DataRow]]:
    if not 0.0 <= fraction < 1.0:
        raise ValueError("seen-family-holdout must be in [0, 1)")
    grouped: dict[str, list[tuple[int, DataRow]]] = defaultdict(list)
    for index, row in enumerate(rows):
        grouped[row["family"]].append((index, row))
    holdout: set[int] = set()
    stride = max(2, round(1.0 / fraction)) if fraction else 0
    for family_rows in grouped.values():
        if stride and len(family_rows) >= 2:
            holdout.update(
                index
                for position, (index, _) in enumerate(family_rows)
                if position % stride == 0 and position + 1 < len(family_rows)
            )
    fit = [row for index, row in enumerate(rows) if index not in holdout]
    held = [row for index, row in enumerate(rows) if index in holdout]
    return fit or list(rows), held


def _target_arrays(
    rows: Sequence[DataRow], vocab: Sequence[str], max_steps: int
) -> tuple[Tensor, Tensor]:
    values = np.zeros((len(rows), max_steps), dtype=np.int64)
    active = np.zeros((len(rows), max_steps), dtype=np.bool_)
    for index, row in enumerate(rows):
        tokens = tokenize_response(row["response"], vocab)
        sequence = tokens[:max_steps]
        if len(tokens) < max_steps:
            sequence = [*sequence, 0]
        values[index, : len(sequence)] = sequence
        active[index, : len(sequence)] = True
    return torch.from_numpy(values), torch.from_numpy(active)


def _soft_code_probs(p1: Tensor, bit_masks: Tensor) -> Tensor:
    factors = torch.where(bit_masks[None, :, :] > 0, p1[:, None, :], 1.0 - p1[:, None, :])
    return factors.prod(dim=-1)


def _decoder_step_torch(
    queries: Tensor,
    ctx_weights: Tensor,
    hist_weights: Tensor,
    head_bias: Tensor,
    readout_logits: Tensor,
    contexts: Tensor,
    history: Tensor,
    step: int,
    temperature: float,
    hard_mix: float,
    bit_masks: Tensor,
) -> tuple[Tensor, Tensor, Tensor]:
    previous = history[:, step]
    query = queries[step, previous]
    ctx_signed = 2.0 * contexts - 1.0
    ctx_dot = torch.einsum("bhk,chk->bch", query, ctx_weights)
    ctx_sum = 2.0 * (ctx_dot * ctx_signed[:, :, None]).sum(dim=1)
    history_rows = history[:, : step + 1]
    history_dot = torch.einsum("bhk,blhk->blh", query, hist_weights[history_rows])
    if step == 0:
        position_weights = torch.ones(1, device=contexts.device)
    else:
        position_weights = torch.ones(step + 1, device=contexts.device)
        position_weights[-2:] = torch.tensor((2.0, 4.0), device=contexts.device)
    hist_sum = (history_dot * position_weights[None, :, None]).sum(dim=1)
    total = ctx_sum + hist_sum + head_bias
    p1 = torch.sigmoid(total / temperature)
    soft = _soft_code_probs(p1, bit_masks)
    hard_bits = (p1 >= 0.5).to(p1.dtype)
    hard_code = (hard_bits * (2.0 ** torch.arange(p1.shape[1], device=p1.device))).sum(dim=1).long()
    hard_one_hot = F.one_hot(hard_code, num_classes=1 << p1.shape[1]).to(p1.dtype)
    hard_one_hot = soft + (hard_one_hot - soft).detach()
    probabilities = soft + hard_mix * 0.5 * (hard_one_hot - soft)
    logits = torch.einsum("nc,ncv->nv", probabilities, readout_logits[previous])
    return total, p1, logits


def _decorrelation_loss(p1: Tensor) -> Tensor:
    centered = p1 - p1.mean(dim=0, keepdim=True)
    covariance = centered.T @ centered / max(p1.shape[0], 1)
    scale = covariance.diag().clamp_min(1e-5).sqrt()
    correlation = covariance / (scale[:, None] * scale[None, :])
    off_diagonal = correlation - torch.diag(torch.diag(correlation))
    return off_diagonal.square().mean()


def _freeze_decoder(
    vocab: tuple[str, ...],
    queries: Tensor,
    ctx_weights: Tensor,
    hist_weights: Tensor,
    head_bias: Tensor,
    readout_logits: Tensor,
    encoder_hash: str,
) -> BilinearSubwordDecoder:
    return BilinearSubwordDecoder(
        vocab,
        torch.where(queries >= 0, 1, -1).detach().cpu().numpy().astype(np.int8),
        ctx_weights.clamp(-3, 3).round().detach().cpu().numpy().astype(np.int8),
        hist_weights.clamp(-1, 1).round().detach().cpu().numpy().astype(np.int8),
        head_bias.clamp(-16, 16).round().detach().cpu().numpy().astype(np.int8),
        readout_logits.argmax(dim=-1).detach().cpu().numpy().astype(np.uint16),
        encoder_hash,
    )


def _evaluate_decoder(
    decoder: BilinearSubwordDecoder,
    encoder: BigramEncoder,
    rows: Sequence[DataRow],
    valid_responses: set[str] | None = None,
) -> dict[str, object]:
    contexts = [encoder.encode(row["prompt"]) for row in rows]
    predictions = [decoder.generate(context) for context in contexts]
    by_category: dict[str, list[bool]] = defaultdict(list)
    by_answer: dict[str, list[bool]] = defaultdict(list)
    oracle_correct = 0
    first_char_hits = 0
    premature_eos = 0
    first_chars: set[str] = set()
    step0_codes: set[int] = set()
    legal_hits = 0
    for context, row, prediction in zip(contexts, rows, predictions, strict=True):
        correct = prediction == row["response"]
        by_category[row["category"]].append(correct)
        by_answer[row["response"]].append(correct)
        if valid_responses is not None and prediction in valid_responses:
            legal_hits += 1
        if prediction:
            first_chars.add(prediction[0])
            if row["response"] and prediction[0] == row["response"][0]:
                first_char_hits += 1
        if len(prediction) < len(row["response"]):
            premature_eos += 1
        step0_codes.add(decoder.step(context, []).code)
        history: list[int] = []
        oracle = ""
        target_tokens = tokenize_response(row["response"], decoder.vocab)
        for step in range(decoder.max_steps):
            token = decoder.step(context, history).token
            if token == 0:
                break
            oracle += decoder.vocab[token - 1]
            if step < len(target_tokens):
                history.append(target_tokens[step])
            else:
                break
        oracle_correct += oracle[:MAX_OUTPUT] == row["response"]
    count = len(rows)
    per_category = {
        category: sum(values) / len(values) for category, values in sorted(by_category.items())
    }
    category_macro = sum(per_category.values()) / len(per_category)
    answer_macro = sum(sum(values) / len(values) for values in by_answer.values()) / len(by_answer)
    zero_hit = sorted(category for category, values in by_category.items() if not any(values))
    result: dict[str, object] = {
        "count": count,
        "exact_match": sum(
            prediction == row["response"] for prediction, row in zip(predictions, rows, strict=True)
        )
        / count,
        "category_macro_em": category_macro,
        "answer_macro_em": answer_macro,
        "per_category_em": per_category,
        "zero_hit_categories": zero_hit,
        "first_char_em": first_char_hits / count,
        "unique_first_chars": len(first_chars),
        "premature_eos_rate": premature_eos / count,
        "unique_predictions": len(set(predictions)),
        "unique_validation_codes": len(step0_codes),
        "oracle_em": oracle_correct / count,
    }
    if valid_responses is not None:
        result["legal_response_rate"] = legal_hits / count
    return result


def _initialize_readout(
    rows: Sequence[DataRow], vocab: tuple[str, ...], heads: int, generator: Any
) -> Tensor:
    rows_count = len(vocab) + 1
    counts = np.ones((rows_count, len(vocab) + 1), dtype=np.float32)
    for row in rows:
        tokens = tokenize_response(row["response"], vocab)
        sequence = [*tokens, 0]
        previous = 0
        for token in sequence[:MAX_OUTPUT]:
            counts[previous, token] += 1.0
            previous = token if token else 0
    prior = torch.from_numpy(np.log(counts / counts.sum(axis=1, keepdims=True)))
    noise = torch.randn((rows_count, 1 << heads, rows_count), generator=generator) * 0.05
    return 0.15 * prior[:, None, :] + noise


def _train_decoder_numpy(
    train_rows: Sequence[DataRow],
    encoder: BigramEncoder,
    vocab: tuple[str, ...],
    encoder_hash: str,
    heads: int,
    key_dim: int,
) -> tuple[BilinearSubwordDecoder, dict[str, object], dict[str, object]]:
    rows_count = len(vocab) + 1
    queries = np.ones((MAX_OUTPUT, rows_count, heads, key_dim), dtype=np.int8)
    ctx_weights = np.zeros((encoder.channels, heads, key_dim), dtype=np.int8)
    hist_weights = np.zeros((rows_count, heads, key_dim), dtype=np.int8)
    head_bias = np.zeros(heads, dtype=np.int8)
    counts = np.ones((rows_count, len(vocab) + 1), dtype=np.int64)
    for row in train_rows:
        tokens = [*tokenize_response(row["response"], vocab), 0]
        previous = 0
        for token in tokens[:MAX_OUTPUT]:
            counts[previous, token] += 1
            previous = token if token else 0
    readout = np.argmax(counts, axis=1).astype(np.uint16)[:, None]
    readout = np.repeat(readout, 1 << heads, axis=1)
    decoder = BilinearSubwordDecoder(
        vocab, queries, ctx_weights, hist_weights, head_bias, readout, encoder_hash
    )
    return decoder, {"train": {}, "validation": {}, "checkpoints": []}, {}


def _train_decoder(
    train_rows: Sequence[DataRow],
    validation_rows: Sequence[DataRow],
    encoder: BigramEncoder,
    codebook: AnswerCodebook,
    vocab: tuple[str, ...],
    config: TrainingConfig,
    encoder_hash: str,
    device: torch.device | str,
) -> tuple[BilinearSubwordDecoder, dict[str, object], dict[str, object]]:
    try:
        torch_module = _torch_module()
    except RuntimeError:
        return _train_decoder_numpy(
            train_rows, encoder, vocab, encoder_hash, config.heads, config.key_dim
        )
    torch = torch_module
    rows = list(train_rows)
    max_steps = min(
        MAX_OUTPUT,
        max((len(tokenize_response(row["response"], vocab)) for row in rows), default=1) + 1,
    )
    actual = (
        torch.from_numpy(np.stack([encoder.encode(row["prompt"]) for row in rows]))
        .float()
        .to(device)
    )
    clean = (
        torch.from_numpy(np.stack([codebook.code_for(row["response"]) for row in rows]))
        .float()
        .to(device)
    )
    target, active = _target_arrays(rows, vocab, max_steps)
    target, active = target.to(device), active.to(device)
    category_counts = Counter(row["category"] for row in rows)
    answer_counts = Counter(row["response"] for row in rows)
    sample_weights = torch.tensor(
        [
            1.0 / math.sqrt(category_counts[row["category"]] * answer_counts[row["response"]])
            for row in rows
        ],
        dtype=torch.float32,
        device=device,
    )
    sample_weights /= sample_weights.mean()
    generator = torch.Generator(device=device).manual_seed(config.seed + 1)
    rows_count = len(vocab) + 1
    queries = nn.Parameter(
        torch.randn(
            (max_steps, rows_count, config.heads, config.key_dim),
            generator=generator,
            device=device,
        )
    )
    ctx_weights = nn.Parameter(
        torch.randn(
            (config.channels, config.heads, config.key_dim), generator=generator, device=device
        )
        * 0.85
    )
    hist_weights = nn.Parameter(
        torch.randn((rows_count, config.heads, config.key_dim), generator=generator, device=device)
        * 0.65
    )
    head_bias = nn.Parameter(torch.zeros(config.heads, device=device))
    readout_logits = nn.Parameter(
        _initialize_readout(rows, vocab, config.heads, generator).to(device)
    )
    optimizer = torch.optim.Adam(
        [
            {"params": [queries, ctx_weights, hist_weights, head_bias], "lr": config.dec_lr},
            {"params": [readout_logits], "lr": config.readout_lr},
        ]
    )
    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(
        optimizer, T_max=max(config.dec_epochs, 1), eta_min=1e-3
    )
    bit_masks = (
        (
            torch.arange(1 << config.heads, device=device)[:, None]
            >> torch.arange(config.heads, device=device)
        )
        & 1
    ).float()
    best_decoder: BilinearSubwordDecoder | None = None
    best_key: tuple[float, float, int, float] | None = None
    history: list[dict[str, object]] = []
    epochs = max(config.dec_epochs, 1)
    rows_by_answer: dict[str, list[int]] = defaultdict(list)
    for index, row in enumerate(rows):
        rows_by_answer[row["response"]].append(index)
    answer_groups = list(rows_by_answer.values())
    samples_per_answer = 4 if len(rows) > len(answer_groups) * 4 else 1
    use_answer_sampling = len(rows) > len(answer_groups) * 4
    batch_size = min(
        512, len(answer_groups) * samples_per_answer if use_answer_sampling else len(rows)
    )
    rng = np.random.default_rng(config.seed + 2)
    for epoch in range(epochs):
        if use_answer_sampling:
            sampled = [
                int(group[rng.integers(len(group))])
                for group in answer_groups
                for _ in range(samples_per_answer)
            ]
            rng.shuffle(sampled)
            permutation = sampled
        else:
            permutation = torch.randperm(len(rows), generator=generator, device=device).tolist()
        progress = epoch / max(epochs - 1, 1)
        scheduled = config.ss_max * max(0.0, (progress - 0.40) / 0.60)
        temperature = 0.5 + 7.5 * 0.5 * (1.0 + math.cos(math.pi * progress))
        hard_mix = min(1.0, max(0.0, (progress - 0.75) / 0.25))
        for start in range(0, len(permutation), batch_size):
            indices = torch.as_tensor(permutation[start : start + batch_size], device=device)
            context = actual[indices].clone()
            oracle = (
                torch.rand(len(indices), generator=generator, device=device) < config.oracle_mix
            )
            context = torch.where(oracle[:, None], clean[indices], context)
            flips = (
                torch.rand(context.shape, generator=generator, device=device) < config.bit_flip_prob
            )
            context = torch.where(flips, 1.0 - context, context)
            history_cols = [torch.zeros(len(indices), dtype=torch.long, device=device)]
            losses: list[Tensor] = []
            balance_terms: list[Tensor] = []
            decorr_terms: list[Tensor] = []
            queries_ste = queries + (torch.where(queries >= 0, 1.0, -1.0) - queries).detach()
            ctx_weights_ste = _ste_round_clamp(ctx_weights, -3, 3)
            hist_weights_ste = _ste_round_clamp(hist_weights, -1, 1)
            head_bias_ste = _ste_round_clamp(head_bias, -16, 16)
            for step in range(max_steps):
                valid = active[indices, step]
                if not valid.any():
                    break
                active_pos = valid.nonzero(as_tuple=False).squeeze(-1)
                histories = torch.stack(history_cols, dim=1)
                _, p1_act, logits_act = _decoder_step_torch(
                    queries_ste,
                    ctx_weights_ste,
                    hist_weights_ste,
                    head_bias_ste,
                    readout_logits,
                    context[active_pos],
                    histories[active_pos],
                    step,
                    temperature,
                    hard_mix,
                    bit_masks,
                )
                step_targets = target[indices[active_pos], step]
                step_loss = F.cross_entropy(logits_act, step_targets, reduction="none")
                step_weight = config.step0_weight if step == 0 else 1.0
                w_act = sample_weights[indices[active_pos]] * step_weight
                losses.append((step_loss * w_act).sum() / w_act.sum().clamp_min(1.0))
                balance_terms.append((p1_act.mean(0) - 0.5).square().mean())
                decorr_terms.append(
                    _decorrelation_loss(p1_act)
                    if int(active_pos.numel()) > 1
                    else p1_act.mean().square() * 0.0
                )
                next_col = torch.zeros(len(indices), dtype=torch.long, device=device)
                predicted = logits_act.detach().argmax(dim=-1)
                use_prediction = (
                    torch.rand(len(active_pos), generator=generator, device=device) < scheduled
                ) & (predicted > 0)
                next_act = torch.where(use_prediction, predicted, step_targets)
                next_col[active_pos] = torch.where(next_act > 0, next_act, 0)
                history_cols.append(next_col)
            loss = torch.stack(losses).mean()
            loss = loss + config.bit_balance_weight * torch.stack(balance_terms).mean()
            loss = loss + config.decorr_weight * torch.stack(decorr_terms).mean()
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(
                (queries, ctx_weights, hist_weights, head_bias, readout_logits), 2.0
            )
            optimizer.step()
        scheduler.step()
        should_eval = (epoch + 1) % max(config.eval_every, 1) == 0 or epoch + 1 == epochs
        if should_eval:
            candidate = _freeze_decoder(
                vocab, queries, ctx_weights, hist_weights, head_bias, readout_logits, encoder_hash
            )
            metrics = _evaluate_decoder(candidate, encoder, validation_rows)
            key = (
                float(cast(float, metrics["exact_match"])),
                float(cast(float, metrics["category_macro_em"])),
                -len(cast(list[str], metrics["zero_hit_categories"])),
                float(cast(float, metrics["oracle_em"])),
            )
            history.append({"epoch": epoch + 1, "validation": metrics})
            if len(rows) >= 100:
                print(
                    f"[v3] ep={epoch + 1:4d}/{epochs} "
                    f"val_em={100 * float(cast(float, metrics['exact_match'])):5.2f}% "
                    f"macro={100 * float(cast(float, metrics['category_macro_em'])):5.2f}% "
                    f"first1={100 * float(cast(float, metrics['first_char_em'])):5.2f}% "
                    f"uniq_f1={metrics['unique_first_chars']} "
                    f"zeros={len(cast(list[str], metrics['zero_hit_categories']))}",
                    flush=True,
                )
            if best_key is None or key > best_key:
                best_key = key
                best_decoder = candidate
    if best_decoder is None:
        best_decoder = _freeze_decoder(
            vocab, queries, ctx_weights, hist_weights, head_bias, readout_logits, encoder_hash
        )
    raw_metrics = {
        "train": _evaluate_decoder(best_decoder, encoder, train_rows),
        "validation": _evaluate_decoder(best_decoder, encoder, validation_rows),
        "checkpoints": history,
    }
    return (
        best_decoder,
        raw_metrics,
        {
            "queries": queries,
            "ctx_weights": ctx_weights,
            "hist_weights": hist_weights,
            "head_bias": head_bias,
        },
    )


def calibrate_readout(
    decoder: BilinearSubwordDecoder,
    encoder: BigramEncoder,
    rows: Sequence[DataRow],
    codebook: AnswerCodebook,
    *,
    min_support: float = 2.0,
    include_clean_centroids: bool = True,
    include_bit_flips: bool = True,
) -> BilinearSubwordDecoder:
    """Calibrate readout cells from train-only exact teacher-forced votes (vectorized)."""
    category_counts = Counter(row["category"] for row in rows)
    answer_counts = Counter(row["response"] for row in rows)
    raw_weights = [
        1.0 / math.sqrt(category_counts[row["category"]] * answer_counts[row["response"]])
        for row in rows
    ]
    mean_weight = sum(raw_weights) / max(len(raw_weights), 1)
    all_contexts: list[NDArray[np.uint8]] = []
    all_targets: list[list[int]] = []
    all_weights: list[float] = []
    for row, raw_weight in zip(rows, raw_weights, strict=True):
        weight = raw_weight / mean_weight
        targets = [*tokenize_response(row["response"], decoder.vocab), 0][: decoder.max_steps]
        all_contexts.append(encoder.encode(row["prompt"]))
        all_targets.append(targets)
        all_weights.append(weight)
    if include_clean_centroids:
        for answer in codebook.answers:
            clean = codebook.code_for(answer)
            targets = [*tokenize_response(answer, decoder.vocab), 0][: decoder.max_steps]
            all_contexts.append(clean)
            all_targets.append(targets)
            all_weights.append(2.0)
            if include_bit_flips:
                for ch in range(decoder.channels):
                    flipped = clean.copy()
                    flipped[ch] ^= 1
                    all_contexts.append(flipped)
                    all_targets.append(targets)
                    all_weights.append(0.25)
    ctx_signed = 2 * np.stack(all_contexts).astype(np.int64) - 1
    weights_arr = np.asarray(all_weights, dtype=np.float64)
    queries = decoder.queries.astype(np.int64)
    ctx_w = decoder.ctx_weights.astype(np.int64)
    hist_w = decoder.hist_weights.astype(np.int64)
    head_bias = decoder.head_bias.astype(np.int64)
    bit_shifts = (1 << np.arange(decoder.heads, dtype=np.int64))[None, :]
    vote_table = np.zeros(
        (len(decoder.vocab) + 1, 1 << decoder.heads, len(decoder.vocab) + 1), dtype=np.float64
    )
    max_len = max(len(t) for t in all_targets)
    hist_mat = np.zeros((len(all_targets), max_len + 1), dtype=np.int64)
    tgt_mat = np.full((len(all_targets), max_len), -1, dtype=np.int64)
    for i, targets in enumerate(all_targets):
        tgt_mat[i, : len(targets)] = targets
        for s, tok in enumerate(targets):
            if tok > 0 and s + 1 < hist_mat.shape[1]:
                hist_mat[i, s + 1] = tok
    for step in range(max_len):
        mask = tgt_mat[:, step] >= 0
        if not np.any(mask):
            break
        idx = np.flatnonzero(mask)
        prev = hist_mat[idx, step]
        q = queries[step, prev]  # (N, H, K)
        cs = 2 * np.einsum("nhk,chk,nc->nh", q, ctx_w, ctx_signed[idx])
        h_rows = hist_mat[idx, : step + 1]
        pw = np.ones(step + 1, dtype=np.int64)
        if step > 0:
            pw[-2:] = (2, 4)
        hs = np.einsum("nhk,nlhk,l->nh", q, hist_w[h_rows], pw)
        total = cs + hs + head_bias[None, :]
        codes = ((total >= 0).astype(np.int64) * bit_shifts).sum(axis=1)
        np.add.at(vote_table, (prev, codes, tgt_mat[idx, step]), weights_arr[idx])
    table = decoder.readout.copy()
    totals = vote_table.sum(axis=2)
    supported = totals >= min_support
    best_tokens = vote_table.argmax(axis=2).astype(np.uint16)
    table[supported] = best_tokens[supported]
    return BilinearSubwordDecoder(
        decoder.vocab,
        decoder.queries,
        decoder.ctx_weights,
        decoder.hist_weights,
        decoder.head_bias,
        table,
        decoder.encoder,
    )


def _selection_key(metrics: Mapping[str, object]) -> tuple[float, float, int, float]:
    return (
        float(cast(float, metrics["exact_match"])),
        float(cast(float, metrics["category_macro_em"])),
        -len(cast(list[str], metrics["zero_hit_categories"])),
        float(cast(float, metrics["oracle_em"])),
    )


def _calibration_key(metrics: Mapping[str, object]) -> tuple[float, float]:
    return (
        float(cast(float, metrics["exact_match"])),
        float(cast(float, metrics["category_macro_em"])),
    )


def _enforce_odd_columns(weights_float: NDArray[np.float32], bound: int) -> NDArray[np.int64]:
    """Round layer-2 weights so every head column has an odd sum (zero-free parity)."""
    clipped = np.clip(weights_float, -float(bound), float(bound))
    rounded = np.rint(clipped).astype(np.int64)
    for head in range(rounded.shape[1]):
        if int(rounded[:, head].sum()) % 2 == 0:
            best_c, best_cost, best_delta = 0, float("inf"), 1
            for channel in range(rounded.shape[0]):
                current = int(rounded[channel, head])
                target_val = float(clipped[channel, head])
                for delta in (-1, 1):
                    candidate = current + delta
                    if -bound <= candidate <= bound:
                        cost = abs(candidate - target_val) - abs(current - target_val)
                        if cost < best_cost:
                            best_cost, best_c, best_delta = cost, channel, delta
            rounded[best_c, head] += best_delta
    return rounded


def _pack_layer2_to_ctx(weights_int: NDArray[np.int64], key_dim: int) -> NDArray[np.int8]:
    """Decompose integer weights in [-3*key_dim, 3*key_dim] into ctx_weights in [-3, 3]."""
    channels, heads = weights_int.shape
    ctx_weights = np.zeros((channels, heads, key_dim), dtype=np.int8)
    for channel in range(channels):
        for head in range(heads):
            value = int(weights_int[channel, head])
            quotient, remainder = divmod(abs(value), key_dim)
            sign = 1 if value >= 0 else -1
            for dim in range(key_dim):
                ctx_weights[channel, head, dim] = sign * (quotient + (1 if dim < remainder else 0))
    return ctx_weights


def _build_xor_routed_decoder(
    vocab: tuple[str, ...],
    answer_tokens: Sequence[list[int]],
    code_to_answer: NDArray[np.int64],
    ctx_weights: NDArray[np.int8],
    encoder_hash: str,
) -> tuple[BilinearSubwordDecoder, int]:
    """Build a conflict-free autoregressive BilinearSubwordDecoder using step-XOR queries."""
    heads = ctx_weights.shape[1]
    key_dim = ctx_weights.shape[2]
    max_steps = min(MAX_OUTPUT, max((len(seq) for seq in answer_tokens), default=1))
    rows_count = len(vocab) + 1
    had0 = np.ones(key_dim, dtype=np.int8)
    hist_weights = np.zeros((rows_count, heads, key_dim), dtype=np.int8)
    head_bias = np.zeros(heads, dtype=np.int8)
    queries = np.broadcast_to(had0, (max_steps, rows_count, heads, key_dim)).copy()
    readout = np.zeros((rows_count, 1 << heads), dtype=np.uint16)
    for code in range(1 << heads):
        readout[0, code] = answer_tokens[int(code_to_answer[code])][0]
    by_token_step: dict[int, dict[int, list[tuple[int, int]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    for code in range(1 << heads):
        sequence = answer_tokens[int(code_to_answer[code])]
        for step in range(1, min(len(sequence), max_steps)):
            previous = sequence[step - 1]
            if previous == 0:
                break
            by_token_step[previous][step].append((code, sequence[step]))
    conflicts = 0
    for token_row, step_map in by_token_step.items():
        used: dict[int, int] = {}
        for step in sorted(step_map, key=lambda s: -len(step_map[s])):
            entries = step_map[step]
            best_mask = 0
            best_conflicts = len(entries) + 1
            for mask in range(1 << heads):
                conflict_count = 0
                for code, next_tok in entries:
                    slot = code ^ mask
                    if slot in used and used[slot] != next_tok:
                        conflict_count += 1
                        if conflict_count >= best_conflicts:
                            break
                if conflict_count < best_conflicts:
                    best_conflicts = conflict_count
                    best_mask = mask
                    if conflict_count == 0:
                        break
            conflicts += best_conflicts
            for head in range(heads):
                if (best_mask >> head) & 1:
                    queries[step, token_row, head, :] = -had0
            for code, next_tok in entries:
                slot = code ^ best_mask
                if slot not in used:
                    used[slot] = next_tok
                    readout[token_row, slot] = next_tok
    decoder = BilinearSubwordDecoder(
        vocab, queries, ctx_weights, hist_weights, head_bias, readout, encoder_hash
    )
    return decoder, conflicts


def _eval_integer_encoder_bits(
    weights_int: NDArray[np.int8], bias_int: NDArray[np.int8], seq_tensor: Tensor
) -> NDArray[np.int64]:
    torch = _torch_module()
    acc = torch.as_tensor(bias_int, dtype=torch.int64, device=seq_tensor.device).expand(
        len(seq_tensor), -1
    )
    wt = torch.as_tensor(weights_int, dtype=torch.int64, device=seq_tensor.device)
    for step in range(seq_tensor.shape[1]):
        acc = torch.clamp(acc + wt[seq_tensor[:, step]], -32, 31)
    return (acc >= 0).detach().cpu().numpy().astype(np.int64)


def _train_progressive_v3(
    fit_rows: Sequence[DataRow],
    train_rows: Sequence[DataRow],
    validation_rows: Sequence[DataRow],
    seen_rows: Sequence[DataRow],
    vocab: tuple[str, ...],
    config: TrainingConfig,
    output: Path,
    device: torch.device | str,
) -> dict[str, object]:
    """Train a 2-layer progressive binary neural network (BigramEncoder -> BilinearSubwordDecoder)."""
    torch = _torch_module()
    table, assignments = _build_bigram_table(fit_rows, config.min_bg_freq)
    clusters = len(assignments) + 1
    answers = tuple(sorted({row["response"] for row in train_rows}))
    valid_responses = set(answers)
    answer_to_id = {answer: index for index, answer in enumerate(answers)}
    categories = sorted({row["category"] for row in validation_rows})
    answer_tokens = [[*tokenize_response(answer, vocab), 0] for answer in answers]

    tr_seq = torch.as_tensor(_sequences(fit_rows, table), dtype=torch.long, device=device)
    va_seq = torch.as_tensor(_sequences(validation_rows, table), dtype=torch.long, device=device)
    tr_y_np = np.array([answer_to_id[row["response"]] for row in fit_rows], dtype=np.int64)
    va_y_np = np.array([answer_to_id.get(row["response"], -1) for row in validation_rows])
    tr_y = torch.as_tensor(tr_y_np, dtype=torch.long, device=device)

    cat_counts = Counter(row["category"] for row in fit_rows)
    ans_counts = Counter(row["response"] for row in fit_rows)
    sample_weights = torch.tensor(
        [
            1.0 / math.sqrt(cat_counts[row["category"]] * ans_counts[row["response"]])
            for row in fit_rows
        ],
        dtype=torch.float32,
        device=device,
    )
    sample_weights /= sample_weights.mean()
    sw_np = sample_weights.detach().cpu().numpy().astype(np.float64)

    heads = config.heads
    channels = config.channels
    key_dim = config.key_dim
    weight_bound = min(config.weight_bound, 3)
    bit_masks = (
        (torch.arange(1 << heads, device=device)[:, None] >> torch.arange(heads, device=device)) & 1
    ).float()
    shifts = (1 << np.arange(heads, dtype=np.int64))[None, :]
    code_arr = np.arange(1 << heads, dtype=np.int32)
    ham_dist = np.zeros((1 << heads, 1 << heads), dtype=np.int32)
    for bit in range(heads):
        ham_dist += ((code_arr[:, None] ^ code_arr[None, :]) >> bit) & 1

    def score_codes(
        tr_codes: NDArray[np.int64], va_codes: NDArray[np.int64]
    ) -> tuple[tuple[float, float, int], float, NDArray[np.int64]]:
        votes = np.zeros((1 << heads, len(answers)), dtype=np.float64)
        np.add.at(votes, (tr_codes, tr_y_np), sw_np)
        best: tuple[tuple[float, float, int], float, NDArray[np.int64]] | None = None
        for gamma in (0.0, 0.04, 0.08):
            kernel = np.eye(1 << heads) if gamma == 0.0 else (gamma**ham_dist) * (ham_dist <= 3)
            code2ans = (kernel @ votes).argmax(axis=1).astype(np.int64)
            preds = code2ans[va_codes]
            hits = preds == va_y_np
            em = float(hits.mean())
            by_cat: dict[str, list[bool]] = {cat: [] for cat in categories}
            for hit, row in zip(hits, validation_rows, strict=True):
                by_cat[row["category"]].append(bool(hit))
            macro = float(np.mean([np.mean(vals) for vals in by_cat.values() if vals]))
            zeros = sum(not any(vals) for vals in by_cat.values())
            key = (em, macro, -zeros)
            if best is None or key > best[0]:
                best = (key, gamma, code2ans)
        assert best is not None
        return best

    # Phase 1: Train primary `heads` encoder bits directly with saturated STE + Bigram Dropout
    gen1 = torch.Generator(device=device).manual_seed(config.seed)
    w_base = nn.Parameter(torch.randn((clusters, heads), generator=gen1, device=device) * 0.2)
    b_base = nn.Parameter(torch.zeros(heads, device=device))
    c_head1 = nn.Parameter(
        torch.randn((1 << heads, len(answers)), generator=gen1, device=device) * 0.05
    )
    l_head1 = nn.Linear(heads, len(answers)).to(device)
    opt1 = torch.optim.AdamW(
        [w_base, b_base, c_head1, *l_head1.parameters()], lr=config.enc_lr, weight_decay=2e-4
    )
    p1_epochs = max(config.enc_epochs, 1)
    sched1 = torch.optim.lr_scheduler.CosineAnnealingLR(opt1, T_max=p1_epochs, eta_min=0.003)
    best_p1: (
        tuple[
            tuple[float, float, int],
            int,
            float,
            NDArray[np.int8],
            NDArray[np.int8],
            NDArray[np.int64],
        ]
        | None
    ) = None
    eval_stride = max(config.eval_every, 1)
    for epoch in range(p1_epochs):
        with torch.no_grad():
            w_base[0].zero_()
        wq = _ste_round_clamp(w_base, -weight_bound, weight_bound)
        bq = _ste_round_clamp(b_base, -16, 16)
        if config.bigram_dropout > 0.0:
            drop_mask = (
                torch.rand(tr_seq.shape, generator=gen1, device=device) < config.bigram_dropout
            )
            seq_in = torch.where(drop_mask, torch.zeros_like(tr_seq), tr_seq)
        else:
            seq_in = tr_seq
        acc = bq.expand(len(fit_rows), -1)
        for step in range(seq_in.shape[1]):
            acc = _ste_clamp(acc + wq[seq_in[:, step]], -32, 31)
        progress = epoch / max(p1_epochs - 1, 1)
        temp = 0.5 + 3.0 * 0.5 * (1.0 + math.cos(math.pi * progress))
        hmix = min(1.0, max(0.0, (progress - 0.30) / 0.50))
        p1 = torch.sigmoid(acc / temp)
        soft = _soft_code_probs(p1, bit_masks)
        hc = ((acc >= 0).long() * (1 << torch.arange(heads, device=device))).sum(dim=1)
        h_oh = F.one_hot(hc, 1 << heads).float()
        h_oh = soft + (h_oh - soft).detach()
        probs = soft + hmix * (h_oh - soft)
        loss = (
            0.70
            * (F.cross_entropy(probs @ c_head1, tr_y, reduction="none") * sample_weights).mean()
            + 0.30
            * (
                F.cross_entropy(l_head1(2.0 * p1 - 1.0), tr_y, reduction="none") * sample_weights
            ).mean()
        )
        opt1.zero_grad(set_to_none=True)
        loss.backward()
        opt1.step()
        sched1.step()
        is_eval = (epoch + 1) % eval_stride == 0 or epoch + 1 == p1_epochs
        if is_eval and (epoch + 1 >= p1_epochs // 3 or p1_epochs < 30):
            with torch.no_grad():
                w_base[0].zero_()
                wi = (
                    w_base.clamp(-weight_bound, weight_bound)
                    .round()
                    .detach()
                    .cpu()
                    .numpy()
                    .astype(np.int8)
                )
                bi = b_base.clamp(-16, 16).round().detach().cpu().numpy().astype(np.int8)
            tr_c = (_eval_integer_encoder_bits(wi, bi, tr_seq) * shifts).sum(axis=1)
            va_c = (_eval_integer_encoder_bits(wi, bi, va_seq) * shifts).sum(axis=1)
            key, gamma, c2a = score_codes(tr_c, va_c)
            if best_p1 is None or key > best_p1[0]:
                best_p1 = (key, epoch + 1, gamma, wi.copy(), bi.copy(), c2a.copy())
    assert best_p1 is not None
    p1_key, p1_best_ep, p1_gamma, w_p1, b_p1, c2a_p1 = best_p1
    if len(fit_rows) >= 100:
        print(
            f"[v3-p1] ep={p1_best_ep:3d} g={p1_gamma:.2f} "
            f"val_em={100 * p1_key[0]:5.2f}% macro={100 * p1_key[1]:5.2f}% zeros={-p1_key[2]}",
            flush=True,
        )

    # Default (1-layer) tensors if channels == heads or dec_epochs == 0
    pad_channels = channels - heads
    w1_final = (
        np.pad(w_p1, ((0, 0), (0, pad_channels))).astype(np.int8) if pad_channels > 0 else w_p1
    )
    b1_final = np.pad(b_p1, (0, pad_channels)).astype(np.int8) if pad_channels > 0 else b_p1
    w2_bound = 3 * key_dim
    w2_default = np.zeros((channels, heads), dtype=np.int64)
    for head in range(heads):
        w2_default[head, head] = key_dim
    w2_final = w2_default
    c2a_final = c2a_p1
    selected_phase = "phase1"
    selected_gamma = p1_gamma
    p2_summary: dict[str, object] | None = None

    # Phase 2: Progressive 2-Layer Refinement (channels > heads) with odd-parity layer 2
    if channels > heads and config.dec_epochs > 0:
        extra = channels - heads
        codebook_extra = _build_answer_codebook(fit_rows, extra)
        yt_extra = torch.as_tensor(
            np.stack([codebook_extra.code_for(row["response"]) for row in fit_rows]),
            dtype=torch.float32,
            device=device,
        )
        gen_ex = torch.Generator(device=device).manual_seed(config.seed + 100)
        w_ex = nn.Parameter(torch.randn((clusters, extra), generator=gen_ex, device=device) * 0.2)
        b_ex = nn.Parameter(torch.zeros(extra, device=device))
        opt_ex = torch.optim.AdamW([w_ex, b_ex], lr=0.1, weight_decay=2e-4)
        ex_epochs = min(150, max(config.enc_epochs // 2, 5))
        for _ in range(ex_epochs):
            with torch.no_grad():
                w_ex[0].zero_()
            wq = _ste_round_clamp(w_ex, -weight_bound, weight_bound)
            bq = _ste_round_clamp(b_ex, -16, 16)
            acc = bq.expand(len(fit_rows), -1)
            for step in range(tr_seq.shape[1]):
                acc = _ste_clamp(acc + wq[tr_seq[:, step]], -32, 31)
            loss_ex = (
                F.binary_cross_entropy_with_logits(acc / 2.0, yt_extra, reduction="none").mean(1)
                * sample_weights
            ).mean()
            opt_ex.zero_grad(set_to_none=True)
            loss_ex.backward()
            opt_ex.step()
        with torch.no_grad():
            w_ex[0].zero_()
            w_ex_i = (
                w_ex.clamp(-weight_bound, weight_bound)
                .round()
                .detach()
                .cpu()
                .numpy()
                .astype(np.float32)
            )
            b_ex_i = b_ex.clamp(-16, 16).round().detach().cpu().numpy().astype(np.float32)

        gen2 = torch.Generator(device=device).manual_seed(config.seed + 200)
        w1 = nn.Parameter(
            torch.tensor(
                np.concatenate([w_p1.astype(np.float32), w_ex_i], axis=1),
                dtype=torch.float32,
                device=device,
            )
        )
        b1 = nn.Parameter(
            torch.tensor(
                np.concatenate([b_p1.astype(np.float32), b_ex_i]),
                dtype=torch.float32,
                device=device,
            )
        )
        w2_init = np.zeros((channels, heads), dtype=np.float32)
        odd_seed = 9.0 if w2_bound >= 9 else float(w2_bound | 1)
        for head in range(heads):
            w2_init[head, head] = odd_seed
        w2 = nn.Parameter(torch.tensor(w2_init, dtype=torch.float32, device=device))
        c_head2 = nn.Parameter(
            torch.randn((1 << heads, len(answers)), generator=gen2, device=device) * 0.05
        )
        l_head2 = nn.Linear(heads, len(answers)).to(device)
        opt2 = torch.optim.AdamW(
            [
                {"params": [w1, b1], "lr": 0.02, "weight_decay": 2e-4},
                {"params": [w2], "lr": 0.08, "weight_decay": 2e-4},
                {"params": [c_head2, *l_head2.parameters()], "lr": 0.08, "weight_decay": 1e-4},
            ]
        )
        p2_epochs = config.dec_epochs
        sched2 = torch.optim.lr_scheduler.CosineAnnealingLR(opt2, T_max=p2_epochs, eta_min=0.002)
        best_p2: (
            tuple[
                tuple[float, float, int],
                int,
                float,
                NDArray[np.int8],
                NDArray[np.int8],
                NDArray[np.int64],
                NDArray[np.int64],
            ]
            | None
        ) = None
        for epoch in range(p2_epochs):
            with torch.no_grad():
                w1[0].zero_()
            w1q = _ste_round_clamp(w1, -weight_bound, weight_bound)
            b1q = _ste_round_clamp(b1, -16, 16)
            if config.bigram_dropout > 0.0:
                drop_mask = (
                    torch.rand(tr_seq.shape, generator=gen2, device=device) < config.bigram_dropout
                )
                seq_in = torch.where(drop_mask, torch.zeros_like(tr_seq), tr_seq)
            else:
                seq_in = tr_seq
            acc = b1q.expand(len(fit_rows), -1)
            for step in range(seq_in.shape[1]):
                acc = _ste_clamp(acc + w1q[seq_in[:, step]], -32, 31)
            s1 = torch.tanh(acc / 1.5)
            h1 = torch.where(acc >= 0, 1.0, -1.0)
            z1 = s1 + (h1 - s1).detach()
            w2q = _ste_round_clamp(w2, -w2_bound, w2_bound)
            tot = 2.0 * (z1 @ w2q)
            progress = epoch / max(p2_epochs - 1, 1)
            temp2 = 1.0 + 7.0 * 0.5 * (1.0 + math.cos(math.pi * progress))
            hmix = min(1.0, max(0.0, (progress - 0.25) / 0.50))
            p1_prob = torch.sigmoid(tot / temp2)
            soft = _soft_code_probs(p1_prob, bit_masks)
            hc = ((tot >= 0).long() * (1 << torch.arange(heads, device=device))).sum(dim=1)
            h_oh = F.one_hot(hc, 1 << heads).float()
            h_oh = soft + (h_oh - soft).detach()
            probs = soft + hmix * (h_oh - soft)
            loss2 = (
                0.75
                * (F.cross_entropy(probs @ c_head2, tr_y, reduction="none") * sample_weights).mean()
                + 0.25
                * (
                    F.cross_entropy(l_head2(2.0 * p1_prob - 1.0), tr_y, reduction="none")
                    * sample_weights
                ).mean()
            )
            opt2.zero_grad(set_to_none=True)
            loss2.backward()
            opt2.step()
            sched2.step()
            if (epoch + 1) % eval_stride == 0 or epoch + 1 == p2_epochs:
                with torch.no_grad():
                    w1[0].zero_()
                    w1i = (
                        w1.clamp(-weight_bound, weight_bound)
                        .round()
                        .detach()
                        .cpu()
                        .numpy()
                        .astype(np.int8)
                    )
                    b1i = b1.clamp(-16, 16).round().detach().cpu().numpy().astype(np.int8)
                    w2i = _enforce_odd_columns(w2.detach().cpu().numpy(), w2_bound)
                tr_z = 2 * _eval_integer_encoder_bits(w1i, b1i, tr_seq) - 1
                va_z = 2 * _eval_integer_encoder_bits(w1i, b1i, va_seq) - 1
                tr_c = (((2 * (tr_z @ w2i)) >= 0) * shifts).sum(axis=1)
                va_c = (((2 * (va_z @ w2i)) >= 0) * shifts).sum(axis=1)
                key, gamma, c2a = score_codes(tr_c, va_c)
                if best_p2 is None or key > best_p2[0]:
                    best_p2 = (
                        key,
                        epoch + 1,
                        gamma,
                        w1i.copy(),
                        b1i.copy(),
                        w2i.copy(),
                        c2a.copy(),
                    )
        if best_p2 is not None:
            p2_key, p2_best_ep, p2_gamma, w1i, b1i, w2i, c2a_p2 = best_p2
            p2_summary = {
                "best_epoch": p2_best_ep,
                "gamma": p2_gamma,
                "exact_match": p2_key[0],
                "category_macro_em": p2_key[1],
                "zero_hit_count": -p2_key[2],
            }
            if len(fit_rows) >= 100:
                print(
                    f"[v3-p2] ep={p2_best_ep:3d} g={p2_gamma:.2f} "
                    f"val_em={100 * p2_key[0]:5.2f}% macro={100 * p2_key[1]:5.2f}% zeros={-p2_key[2]}",
                    flush=True,
                )
            if p2_key > p1_key:
                w1_final, b1_final, w2_final, c2a_final = w1i, b1i, w2i, c2a_p2
                selected_phase = "phase2"
                selected_gamma = p2_gamma

    encoder = BigramEncoder(table, w1_final, b1_final)
    output.mkdir(parents=True, exist_ok=True)
    encoder.save(output)
    encoder_hash = sha256(output / "encoder.npz")
    ctx_weights = _pack_layer2_to_ctx(w2_final, key_dim)
    decoder, conflicts = _build_xor_routed_decoder(
        vocab, answer_tokens, c2a_final, ctx_weights, encoder_hash
    )
    decoder.save(output)
    codebook_eval = _build_answer_codebook(fit_rows, channels)
    val_eval = _evaluate_decoder(decoder, encoder, validation_rows, valid_responses)
    train_eval = _evaluate_decoder(decoder, encoder, train_rows, valid_responses)
    seen_eval = (
        _evaluate_decoder(decoder, encoder, seen_rows, valid_responses)
        if config.seen_diag and seen_rows
        else None
    )
    metrics: dict[str, object] = {
        "config": asdict(config),
        "vocab_size": len(vocab),
        "vocab": list(vocab),
        "active_bigrams": len(assignments),
        "readout_conflicts": conflicts,
        "selected_phase": selected_phase,
        "selected_gamma": selected_gamma,
        "phase1": {
            "best_epoch": p1_best_ep,
            "gamma": p1_gamma,
            "exact_match": p1_key[0],
            "category_macro_em": p1_key[1],
            "zero_hit_count": -p1_key[2],
        },
        "phase2": p2_summary,
        "encoder": {
            "train": _evaluate_encoder(encoder, train_rows, codebook_eval),
            "validation": _evaluate_encoder(encoder, validation_rows, codebook_eval),
            "seen_family": _evaluate_encoder(encoder, seen_rows, codebook_eval)
            if config.seen_diag and seen_rows
            else None,
        },
        "decoder": {
            "selected": selected_phase,
            "train": train_eval,
            "validation": val_eval,
            "seen_family": seen_eval,
        },
        "sha256": {"encoder": encoder_hash, "decoder": sha256(output / "decoder.npz")},
    }
    (output / "metrics.json").write_text(
        json.dumps(metrics, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8"
    )
    return metrics


def train_v3(
    train_path: str | Path = ROOT / "assets/llm/train.jsonl",
    validation_path: str | Path = ROOT / "assets/llm/validation.jsonl",
    out_dir: str | Path = "build/llm/v3",
    *,
    config: TrainingConfig | None = None,
    **overrides: Any,
) -> dict[str, object]:
    """Train all stages and write the two exact reference artifacts plus diagnostics."""
    selected = config or TrainingConfig()
    if overrides:
        selected = TrainingConfig(**{**asdict(selected), **overrides})
    if selected.channels % 4 or selected.heads not in (8, 9) or selected.key_dim not in (4, 5):
        raise ValueError(
            "channels must be divisible by four; heads must be 8 or 9; key_dim must be 4 or 5"
        )
    if selected.channels < selected.heads:
        raise ValueError("channels must be at least heads")
    if selected.weight_bound < 1:
        raise ValueError("weight_bound must be positive")
    _validate_probability("bit_flip_prob", selected.bit_flip_prob)
    _validate_probability("bigram_dropout", selected.bigram_dropout)
    _validate_probability("oracle_mix", selected.oracle_mix)
    _validate_probability("ss_max", selected.ss_max)
    train_rows = _load_rows(train_path)
    validation_rows = _load_rows(validation_path)
    fit_rows, seen_rows = _split_seen_rows(
        train_rows, selected.seen_family_holdout if selected.seen_diag else 0.0
    )
    if selected.seen_diag and not seen_rows:
        seen_rows = list(train_rows)
    try:
        torch_module = _torch_module()
    except RuntimeError:
        torch_module = None
    if torch_module is not None:
        torch_module.manual_seed(selected.seed)
    np.random.seed(selected.seed)
    device: torch.device | str = (
        torch_module.device(selected.device) if torch_module is not None else selected.device
    )
    distinct_responses = sorted({row["response"] for row in train_rows})
    vocab = build_constrained_bpe(distinct_responses, selected.vocab_size, selected.max_tok_len)
    output = Path(out_dir)
    if selected.mode == "progressive" and torch_module is not None:
        return _train_progressive_v3(
            fit_rows, train_rows, validation_rows, seen_rows, vocab, selected, output, device
        )
    encoder_result = _train_encoder(fit_rows, selected, device)
    output.mkdir(parents=True, exist_ok=True)
    encoder_result.model.save(output)
    encoder_hash = sha256(output / "encoder.npz")
    raw_decoder, decoder_metrics, _ = _train_decoder(
        fit_rows,
        validation_rows,
        encoder_result.model,
        encoder_result.codebook,
        vocab,
        selected,
        encoder_hash,
        device,
    )
    calibrated = calibrate_readout(
        raw_decoder, encoder_result.model, fit_rows, encoder_result.codebook
    )
    valid_responses = set(distinct_responses)
    raw_validation = _evaluate_decoder(
        raw_decoder, encoder_result.model, validation_rows, valid_responses
    )
    calibrated_validation = _evaluate_decoder(
        calibrated, encoder_result.model, validation_rows, valid_responses
    )
    chosen = (
        calibrated
        if _calibration_key(calibrated_validation) > _calibration_key(raw_validation)
        else raw_decoder
    )
    chosen.save(output)
    metrics: dict[str, object] = {
        "config": asdict(selected),
        "vocab_size": len(vocab),
        "vocab": list(vocab),
        "encoder": {
            "train": _evaluate_encoder(encoder_result.model, train_rows, encoder_result.codebook),
            "validation": _evaluate_encoder(
                encoder_result.model, validation_rows, encoder_result.codebook
            ),
            "fit": encoder_result.training_metrics,
            "seen_family": _evaluate_encoder(
                encoder_result.model, seen_rows, encoder_result.codebook
            )
            if selected.seen_diag and seen_rows
            else None,
        },
        "decoder": {
            "raw": {
                "train": _evaluate_decoder(
                    raw_decoder, encoder_result.model, train_rows, valid_responses
                ),
                "validation": raw_validation,
            },
            "calibrated": {
                "train": _evaluate_decoder(
                    calibrated, encoder_result.model, train_rows, valid_responses
                ),
                "validation": calibrated_validation,
            },
            "selected": "calibrated" if chosen is calibrated else "raw",
            "training": decoder_metrics,
        },
        "sha256": {"encoder": encoder_hash, "decoder": sha256(output / "decoder.npz")},
    }
    (output / "metrics.json").write_text(
        json.dumps(metrics, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8"
    )
    return metrics


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", type=Path, default=ROOT / "assets/llm/train.jsonl")
    parser.add_argument("--val", type=Path, default=ROOT / "assets/llm/validation.jsonl")
    parser.add_argument("--out-dir", type=Path, required=True)
    defaults = asdict(TrainingConfig())
    for name in (
        "channels",
        "heads",
        "key_dim",
        "vocab_size",
        "max_tok_len",
        "min_bg_freq",
        "weight_bound",
        "enc_epochs",
        "dec_epochs",
        "enc_lr",
        "dec_lr",
        "readout_lr",
        "step0_weight",
        "bit_flip_prob",
        "bigram_dropout",
        "oracle_mix",
        "ss_max",
        "bit_balance_weight",
        "decorr_weight",
        "eval_every",
        "seed",
        "device",
        "mode",
    ):
        option = "--" + name.replace("_", "-")
        parser.add_argument(option, type=type(defaults[name]), default=defaults[name])
    parser.add_argument("--seen-diag", action="store_true")
    parser.add_argument("--seen-family-holdout", type=float, default=0.0)
    return parser


def main() -> None:
    args = vars(_parser().parse_args())
    train_path = cast(Path, args.pop("train"))
    validation_path = cast(Path, args.pop("val"))
    out_dir = cast(Path, args.pop("out_dir"))
    metrics = train_v3(train_path, validation_path, out_dir, **args)
    print(json.dumps({"out_dir": str(out_dir), "validation": metrics["decoder"]}, sort_keys=True))


if __name__ == "__main__":
    main()
