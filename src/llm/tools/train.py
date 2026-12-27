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
from src.llm.model import ENC_LEN, MAX_OUTPUT, BigramEncoder, BilinearSubwordDecoder, sha256


def _torch_module() -> Any:
    """Load Torch lazily."""
    try:
        import torch as torch_module
        import torch.nn.functional as functional
    except Exception as exc:
        raise RuntimeError(f"PyTorch unavailable: {exc}") from exc
    globals()["torch"] = torch_module
    globals()["nn"] = torch_module.nn
    globals()["F"] = functional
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
    bigram_dropout: float = 0.15
    eval_every: int = 10
    seed: int = 42
    device: str = "cpu"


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


def evaluate_model(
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


def _soft_code_probs(p1: Tensor, bit_masks: Tensor) -> Tensor:
    factors = torch.where(bit_masks[None, :, :] > 0, p1[:, None, :], 1.0 - p1[:, None, :])
    return factors.prod(dim=-1)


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
    val_eval = evaluate_model(decoder, encoder, validation_rows, valid_responses)
    train_eval = evaluate_model(decoder, encoder, train_rows, valid_responses)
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
        },
        "decoder": {
            "selected": selected_phase,
            "train": train_eval,
            "validation": val_eval,
        },
        "sha256": {"encoder": encoder_hash, "decoder": sha256(output / "decoder.npz")},
    }
    (output / "metrics.json").write_text(
        json.dumps(metrics, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8"
    )
    return metrics


def train(
    train_path: str | Path = ROOT / "assets/llm/train.jsonl",
    validation_path: str | Path = ROOT / "assets/llm/validation.jsonl",
    out_dir: str | Path = "build/llm",
    *,
    config: TrainingConfig | None = None,
    **overrides: Any,
) -> dict[str, object]:
    """Train the progressive model and export its artifacts and diagnostics."""
    selected = config or TrainingConfig()
    if overrides:
        selected = TrainingConfig(**{**asdict(selected), **overrides})
    if selected.channels % 4 or selected.heads not in (8, 9) or selected.key_dim not in (4, 5):
        raise ValueError(
            "channels must be divisible by four; heads must be 8 or 9; key_dim must be 4 or 5"
        )
    if selected.channels < selected.heads or selected.weight_bound < 1:
        raise ValueError("channels must be at least heads and weight_bound must be positive")
    _validate_probability("bigram_dropout", selected.bigram_dropout)
    train_rows = _load_rows(train_path)
    validation_rows = _load_rows(validation_path)
    torch_module = _torch_module()
    torch_module.manual_seed(selected.seed)
    np.random.seed(selected.seed)
    vocab = build_constrained_bpe(
        sorted({row["response"] for row in train_rows}), selected.vocab_size, selected.max_tok_len
    )
    return _train_progressive_v3(
        train_rows,
        train_rows,
        validation_rows,
        vocab,
        selected,
        Path(out_dir),
        torch_module.device(selected.device),
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--train", type=Path, default=ROOT / "assets/llm/train.jsonl")
    parser.add_argument("--val", type=Path, default=ROOT / "assets/llm/validation.jsonl")
    parser.add_argument("--out-dir", type=Path, required=True)
    defaults = asdict(TrainingConfig())
    for name in (
        "channels",
        "heads",
        "vocab_size",
        "max_tok_len",
        "min_bg_freq",
        "enc_epochs",
        "dec_epochs",
        "enc_lr",
        "bigram_dropout",
        "eval_every",
        "seed",
        "device",
    ):
        parser.add_argument(
            "--" + name.replace("_", "-"), type=type(defaults[name]), default=defaults[name]
        )
    return parser


def main() -> None:
    args = vars(_parser().parse_args())
    train_path = cast(Path, args.pop("train"))
    validation_path = cast(Path, args.pop("val"))
    out_dir = cast(Path, args.pop("out_dir"))
    metrics = train(train_path, validation_path, out_dir, **args)
    print(json.dumps({"out_dir": str(out_dir), "validation": metrics["decoder"]}, sort_keys=True))


if __name__ == "__main__":
    main()
