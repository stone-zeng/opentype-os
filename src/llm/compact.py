"""Integer reference for the four-head, ternary-output font encoder."""

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from . import tokenizer
from .artifacts import sha256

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

    def __post_init__(self):
        for name, shape, bound in (
            ("scores", (ASCII_COUNT, SOURCES, HEADS), 1),
            ("values", (SOURCES, HEADS, VALUE_DIM), 1),
            ("projection", (HEADS, 3**VALUE_DIM, CONTEXT_SIZE), 2),
            ("residual", (ASCII_COUNT, CONTEXT_SIZE), 2),
        ):
            data = getattr(self, name)
            if (
                data.shape != shape
                or data.dtype != np.int8
                or data.min() < -bound
                or data.max() > bound
            ):
                raise ValueError(f"invalid compact encoder tensor: {name}")
        if not self.values.all():
            raise ValueError("V must be binary (-1 or +1)")

    @classmethod
    def load(cls, directory):
        directory = Path(directory)
        with np.load(directory / "encoder.npz", allow_pickle=False) as data:
            if data["version"].item() != 1:
                raise ValueError("unsupported compact encoder version")
            if data["teacher"].item() != sha256(directory / "model.npz"):
                raise ValueError("encoder and model weights do not match")
            return cls(data["scores"], data["values"], data["projection"], data["residual"])

    def step(self, text, trits):
        """Evaluate one active chunk with its six ordered context keys."""
        ids = tokenizer.encode(text, CHUNK_SIZE)
        if not ids:
            raise ValueError("empty chunks preserve the prior state")
        trits = np.asarray(trits)
        if (
            trits.shape != (CONTEXT_SIZE,)
            or trits.dtype.kind not in "iu"
            or not np.isin(trits, [-1, 0, 1]).all()
        ):
            raise ValueError("expected six ternary context values")
        context = ASCII_COUNT + 3 * np.arange(CONTEXT_SIZE) + trits.astype(np.int64) + 1
        tokens = np.asarray(ids) - tokenizer.FIRST
        sources = np.concatenate((context, tokens))
        query = tokens[-1]
        scores = self.scores[query, sources]
        weights = 1 << (scores.astype(np.int64) + 1)
        weights[CONTEXT_SIZE:] *= POSITION_WEIGHTS[-len(tokens) :]
        den = weights.sum(axis=0)
        num = (weights[:, :, None] * self.values[sources]).sum(axis=0)
        # Nearest ternary quantization of 2 * attention, with ties toward +infinity.
        heads = np.clip((4 * num + den[:, None]) // (2 * den[:, None]), -1, 1)
        codes = (heads + 1) @ (3 ** np.arange(VALUE_DIM))
        projected = self.residual[query] + self.projection[np.arange(HEADS), codes].sum(axis=0)
        return Chunk(scores, weights, num, den, heads, projected, np.sign(projected))

    def trace(self, text):
        tokenizer.encode(text, ENC_LEN)
        trits = np.zeros(CONTEXT_SIZE, dtype=np.int64)
        for start in range(0, len(text), CHUNK_SIZE):
            chunk = self.step(text[start : start + CHUNK_SIZE], trits)
            yield chunk
            trits = chunk.trits

    def encode(self, text):
        trits = np.zeros(CONTEXT_SIZE, dtype=np.int64)
        for chunk in self.trace(text):
            trits = chunk.trits
        return trits
