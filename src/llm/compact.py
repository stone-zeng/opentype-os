"""Integer references for the compact GSUB encoder and decoder."""

from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Self

import numpy as np
from numpy.typing import ArrayLike

from src.llm import tokenizer
from src.llm.artifacts import sha256

ENC_LEN = 35
CHUNK_SIZE = 8
CONTEXT_SIZE = 6
HEADS = 4
VALUE_DIM = 4
ASCII_COUNT = tokenizer.VOCAB - tokenizer.FIRST
SOURCES = ASCII_COUNT + 3 * CONTEXT_SIZE
# Relative to the last token, with a distinct four-head weight pattern at each distance.
POSITION_WEIGHTS = 1 + ((np.array([1, 2, 4, 8, 3, 6, 12, 9])[:, None] >> np.arange(HEADS)) & 1)
MAX_SUM = 4 * (CONTEXT_SIZE + int(POSITION_WEIGHTS.sum(axis=0).max()))


def context_ids(trits: ArrayLike) -> np.ndarray:
    """Encode the six ternary digits as distinct keys in 0..17, preserving order."""
    trits = np.asarray(trits)
    if (
        trits.shape != (CONTEXT_SIZE,)
        or trits.dtype.kind not in "iu"
        or not np.isin(trits, [-1, 0, 1]).all()
    ):
        raise ValueError("expected six ternary context values")
    return 3 * np.arange(CONTEXT_SIZE) + trits.astype(np.int64) + 1


@dataclass(frozen=True)
class Chunk:
    scores: np.ndarray
    weights: np.ndarray
    numerators: np.ndarray
    denominators: np.ndarray
    heads: np.ndarray
    projection: np.ndarray
    trits: np.ndarray


@dataclass(frozen=True)
class CompactEncoder:
    """Factorized QK, binary V and head-local FFN tables frozen after distillation."""

    scores: np.ndarray
    values: np.ndarray
    projection: np.ndarray
    residual: np.ndarray
    version: int = 1

    @property
    def max_sum(self) -> int:
        return MAX_SUM if self.version == 1 else 4 * (CONTEXT_SIZE + CHUNK_SIZE)

    def __post_init__(self) -> None:
        if self.version not in (1, 2):
            raise ValueError("unsupported compact encoder version")
        sources = SOURCES if self.version == 1 else 3 * CONTEXT_SIZE + CHUNK_SIZE * ASCII_COUNT
        for name, shape, bound in (
            ("scores", (ASCII_COUNT, sources, HEADS), 1),
            ("values", (sources, HEADS, VALUE_DIM), 1),
            ("projection", (HEADS, 3**VALUE_DIM, CONTEXT_SIZE), 2),
            ("residual", (ASCII_COUNT, CONTEXT_SIZE), 2),
        ):
            data = getattr(self, name)
            if (
                data.shape != shape
                or data.dtype != np.int8
                or data.min() < (-2 if name == "scores" and self.version == 2 else -bound)
                or data.max() > bound
            ):
                raise ValueError(f"invalid compact encoder tensor: {name}")
        if not self.values.all():
            raise ValueError("V must be binary (-1 or +1)")
        if self.version == 2:
            q = np.arange(ASCII_COUNT)
            if (self.scores[q, 3 * CONTEXT_SIZE + (CHUNK_SIZE - 1) * ASCII_COUNT + q] < -1).any():
                raise ValueError("final query must have nonzero self attention")

    @classmethod
    def load(cls, directory: str | Path) -> Self:
        directory = Path(directory)
        with np.load(directory / "encoder.npz", allow_pickle=False) as data:
            version = int(data["version"].item())
            if version not in (1, 2):
                raise ValueError("unsupported compact encoder version")
            if (version == 1 or "teacher" in data) and data["teacher"].item() != sha256(
                directory / "model.npz"
            ):
                raise ValueError("encoder and model weights do not match")
            return cls(
                data["scores"], data["values"], data["projection"], data["residual"], version
            )

    def step(self, text: str, trits: ArrayLike) -> Chunk:
        """Evaluate one active chunk with its six ordered context keys."""
        ids = tokenizer.encode(text, CHUNK_SIZE)
        if not ids:
            raise ValueError("empty chunks preserve the prior state")
        context = context_ids(trits) + (ASCII_COUNT if self.version == 1 else 0)
        tokens = np.asarray(ids) - tokenizer.FIRST
        if self.version == 2:
            tokens = (
                3 * CONTEXT_SIZE
                + np.arange(CHUNK_SIZE - len(tokens), CHUNK_SIZE) * ASCII_COUNT
                + tokens
            )
        sources = np.concatenate((context, tokens))
        query = ids[-1] - tokenizer.FIRST
        scores = self.scores[query, sources]
        weights = np.where(scores == -2, 0, 1 << np.maximum(scores.astype(np.int64) + 1, 0))
        if self.version == 1:
            weights[CONTEXT_SIZE:] *= POSITION_WEIGHTS[-len(tokens) :]
        den = weights.sum(axis=0)
        num = (weights[:, :, None] * self.values[sources]).sum(axis=0)
        # Nearest ternary quantization of 2 * attention, with ties toward +infinity.
        heads = np.clip((4 * num + den[:, None]) // (2 * den[:, None]), -1, 1)
        codes = (heads + 1) @ (3 ** np.arange(VALUE_DIM))
        projected = self.residual[query] + self.projection[np.arange(HEADS), codes].sum(axis=0)
        return Chunk(scores, weights, num, den, heads, projected, np.sign(projected))

    def trace(self, text: str) -> Iterator[Chunk]:
        tokenizer.encode(text, ENC_LEN)
        trits = np.zeros(CONTEXT_SIZE, dtype=np.int64)
        for start in range(0, len(text), CHUNK_SIZE):
            chunk = self.step(text[start : start + CHUNK_SIZE], trits)
            yield chunk
            trits = chunk.trits

    def encode(self, text: str) -> np.ndarray:
        trits = np.zeros(CONTEXT_SIZE, dtype=np.int64)
        for chunk in self.trace(text):
            trits = chunk.trits
        return trits


# Decoder inputs 0..17 are the six ordered trits. BOS and ASCII occupy 18..113.
# The readout uses rows 0..95 (BOS followed by printable ASCII), and emits EOS or ASCII.
DEC_HEADS = 8
KEY_DIM = 4
MAX_OUTPUT = 16
BOS_INDEX = 3 * CONTEXT_SIZE
READOUT_ROWS = ASCII_COUNT + 1
DEC_SOURCES = BOS_INDEX + READOUT_ROWS


def history_weights(step: int, version: int = 1) -> tuple[int, ...]:
    """Bias attention toward the six context tokens and the two most recent inputs."""
    return (
        (2,) * CONTEXT_SIZE
        + (1,) * max(0, step - 1)
        + ((2, 4) if step else (4 if version == 1 else 1,))
    )


@dataclass(frozen=True)
class DecodeStep:
    sums: np.ndarray
    code: int
    token: int


@dataclass(frozen=True)
class CompactDecoder:
    """Binary Q/K/V projections and a fused single-token FFN/greedy readout."""

    queries: np.ndarray
    keys: np.ndarray
    values: np.ndarray
    readout: np.ndarray
    version: int = 1

    def __post_init__(self) -> None:
        if self.version not in (1, 2):
            raise ValueError("unsupported compact decoder version")
        for name, shape in (
            ("queries", (MAX_OUTPUT, READOUT_ROWS, DEC_HEADS, KEY_DIM)),
            ("keys", (DEC_SOURCES, DEC_HEADS, KEY_DIM)),
            ("values", (DEC_SOURCES, DEC_HEADS)),
        ):
            x = getattr(self, name)
            if x.shape != shape or x.dtype != np.int8 or not np.all((x == -1) | (x == 1)):
                raise ValueError(f"invalid binary decoder tensor: {name}")
        if (
            self.readout.shape != (READOUT_ROWS, 1 << DEC_HEADS)
            or self.readout.dtype != np.uint8
            or self.readout.min() < tokenizer.EOS
            or self.readout.max() >= tokenizer.VOCAB
        ):
            raise ValueError("invalid decoder readout")

    @classmethod
    def load(cls, directory: str | Path) -> Self:
        directory = Path(directory)
        with np.load(directory / "decoder.npz", allow_pickle=False) as data:
            version = int(data["version"].item())
            if version not in (1, 2):
                raise ValueError("unsupported compact decoder version")
            if (version == 1 or "encoder" in data) and data["encoder"].item() != sha256(
                directory / "encoder.npz"
            ):
                raise ValueError("decoder and encoder weights do not match")
            return cls(data["queries"], data["keys"], data["values"], data["readout"], version)

    def step(self, trits: ArrayLike, prefix: str) -> DecodeStep:
        """Attend to the ordered context, BOS and all previous characters."""
        context = context_ids(trits)
        tokens = tokenizer.encode(prefix, MAX_OUTPUT - 1)
        rows = [0, *(t - tokenizer.EOS for t in tokens)]
        sources = np.concatenate((context, BOS_INDEX + np.array(rows)))
        query = self.queries[len(tokens), rows[-1]]
        scores = (query * self.keys[sources]).sum(axis=-1)
        # Binary four-wide dot products are even. Multiplication by four makes
        # exp2(score / sqrt(4)) integral. Normalization cannot change the sign.
        weights = (1 << (2 + scores // 2)) * np.array(history_weights(len(tokens), self.version))[
            :, None
        ]
        sums = (weights * self.values[sources]).sum(axis=0)
        code = int((sums >= 0) @ (1 << np.arange(DEC_HEADS)))
        return DecodeStep(sums, code, int(self.readout[rows[-1], code]))

    def generate(self, trits: ArrayLike) -> str:
        text = ""
        for _ in range(MAX_OUTPUT):
            token = self.step(trits, text).token
            if token == tokenizer.EOS:
                break
            text += tokenizer.decode([token])
        return text
