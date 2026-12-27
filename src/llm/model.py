"""Integer reference models for the version-three language model."""

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Self

import numpy as np
from numpy.typing import ArrayLike, NDArray

ENC_LEN = 35
MAX_OUTPUT = 16
CHARS = "abcdefghijklmnopqrstuvwxyz0123456789 +-*/?.=,:!_"
CHAR_CLASSES = {character: index + 1 for index, character in enumerate(CHARS)}


def sha256(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _check_array(name: str, value: np.ndarray, shape: tuple[int, ...], dtype: np.dtype) -> None:
    if value.shape != shape or value.dtype != dtype:
        raise ValueError(f"invalid {name} tensor")


@dataclass(frozen=True)
class BigramEncoder:
    """A saturated integer bigram classifier with a binary output code."""

    bg_table: NDArray[np.uint16]
    weights: NDArray[np.int8]
    bias: NDArray[np.int8]
    version: int = 3

    def __post_init__(self) -> None:
        if self.version != 3:
            raise ValueError("unsupported bigram encoder version")
        if self.weights.ndim != 2 or self.weights.shape[1] == 0:
            raise ValueError("invalid weights tensor")
        clusters, channels = self.weights.shape
        _check_array("bg_table", self.bg_table, (49, 49), np.dtype(np.uint16))
        _check_array("weights", self.weights, (clusters, channels), np.dtype(np.int8))
        _check_array("bias", self.bias, (channels,), np.dtype(np.int8))
        if channels % 4 or np.any(self.bg_table >= clusters):
            raise ValueError("invalid bigram encoder dimensions")
        if np.any(self.bg_table[0, :] >= clusters) or np.any(self.bg_table[:, 0] >= clusters):
            raise ValueError("invalid bigram encoder table")
        if np.any(self.weights < -3) or np.any(self.weights > 3):
            raise ValueError("bigram weights out of range")
        if np.any(self.bias < -16) or np.any(self.bias > 16):
            raise ValueError("bigram bias out of range")
        if np.any(self.weights[0] != 0):
            raise ValueError("cluster zero must be all zero")

    @property
    def channels(self) -> int:
        return self.weights.shape[1]

    @staticmethod
    def fold(character: str) -> int:
        """Fold one printable character into the fixed 49-class alphabet."""
        if len(character) != 1:
            raise ValueError("expected one character")
        return CHAR_CLASSES.get(character.lower(), 0)

    def _classes(self, text: str) -> list[int]:
        if not isinstance(text, str):
            raise TypeError("text must be a string")
        if not 1 <= len(text) <= ENC_LEN:
            raise ValueError("text must contain between one and 35 characters")
        if any(not 32 <= ord(character) <= 126 for character in text):
            raise ValueError("only printable ASCII is supported")
        return [self.fold(character) for character in text]

    def encode(self, text: str) -> NDArray[np.uint8]:
        """Encode a prompt using the exact saturated GSUB recurrence."""
        classes = self._classes(text)
        pairs = zip((0, *classes), (*classes, 0), strict=True)
        accumulator = self.bias.astype(np.int64).copy()
        for previous, current in pairs:
            accumulator = np.clip(
                accumulator + self.weights[int(self.bg_table[previous, current])].astype(np.int64),
                -32,
                31,
            )
        return (accumulator >= 0).astype(np.uint8)

    def save(self, path: str | Path) -> None:
        directory = Path(path)
        directory.mkdir(parents=True, exist_ok=True)
        np.savez(
            directory / "encoder.npz",
            version=np.asarray(self.version, dtype=np.uint8),
            bg_table=self.bg_table,
            weights=self.weights,
            bias=self.bias,
        )

    @classmethod
    def load(cls, directory: str | Path) -> Self:
        with np.load(Path(directory) / "encoder.npz", allow_pickle=False) as data:
            if int(data["version"].item()) != 3:
                raise ValueError("unsupported bigram encoder version")
            return cls(data["bg_table"], data["weights"], data["bias"], version=3)


@dataclass(frozen=True)
class DecodeStep:
    """The integer score and readout selected by one decoder step."""

    sums: NDArray[np.int64]
    code: int
    token: int


@dataclass(frozen=True)
class BilinearSubwordDecoder:
    """A signed bilinear attention decoder over a constrained subword vocabulary."""

    vocab: tuple[str, ...]
    queries: NDArray[np.int8]
    ctx_weights: NDArray[np.int8]
    hist_weights: NDArray[np.int8]
    head_bias: NDArray[np.int8]
    readout: NDArray[np.uint16]
    encoder: str
    version: int = 3

    def __post_init__(self) -> None:
        if self.version != 3:
            raise ValueError("unsupported bilinear decoder version")
        if not self.vocab or any(
            not isinstance(token, str)
            or not 1 <= len(token) <= 6
            or any(not 32 <= ord(character) <= 126 for character in token)
            for token in self.vocab
        ):
            raise ValueError("invalid subword vocabulary")
        max_steps, rows, heads, key_dim = self.queries.shape
        vocab_size = len(self.vocab)
        if not 1 <= max_steps <= MAX_OUTPUT or heads not in (8, 9) or key_dim not in (4, 5):
            raise ValueError("invalid decoder dimensions")
        _check_array(
            "queries", self.queries, (max_steps, vocab_size + 1, heads, key_dim), np.dtype(np.int8)
        )
        _check_array(
            "ctx_weights", self.ctx_weights, (self._channels, heads, key_dim), np.dtype(np.int8)
        )
        _check_array(
            "hist_weights", self.hist_weights, (vocab_size + 1, heads, key_dim), np.dtype(np.int8)
        )
        _check_array("head_bias", self.head_bias, (heads,), np.dtype(np.int8))
        _check_array("readout", self.readout, (vocab_size + 1, 1 << heads), np.dtype(np.uint16))
        if np.any((self.queries != -1) & (self.queries != 1)):
            raise ValueError("queries must be signed binary values")
        if np.any(self.ctx_weights < -3) or np.any(self.ctx_weights > 3):
            raise ValueError("context weights out of range")
        if np.any(self.hist_weights < -3) or np.any(self.hist_weights > 3):
            raise ValueError("history weights out of range")
        if np.any(self.head_bias < -16) or np.any(self.head_bias > 16):
            raise ValueError("head bias out of range")
        if np.any(self.readout > vocab_size):
            raise ValueError("invalid decoder readout")
        if not isinstance(self.encoder, str) or len(self.encoder) != 64:
            raise ValueError("invalid encoder hash")
        if rows != vocab_size + 1:
            raise ValueError("invalid decoder rows")

    @property
    def _channels(self) -> int:
        return self.ctx_weights.shape[0] if self.ctx_weights.ndim == 3 else 0

    @property
    def channels(self) -> int:
        return self.ctx_weights.shape[0]

    @property
    def max_steps(self) -> int:
        return self.queries.shape[0]

    @property
    def heads(self) -> int:
        return self.queries.shape[2]

    @property
    def key_dim(self) -> int:
        return self.queries.shape[3]

    def _validate_bits(self, bits: ArrayLike) -> NDArray[np.uint8]:
        values = np.asarray(bits)
        if values.shape != (self.channels,) or np.any((values != 0) & (values != 1)):
            raise ValueError("expected binary encoder bits")
        return values.astype(np.uint8)

    def step(self, bits: ArrayLike, history_tokens: ArrayLike) -> DecodeStep:
        """Evaluate one autoregressive subword step exactly."""
        context = self._validate_bits(bits)
        history = [int(token) for token in np.asarray(history_tokens).tolist()]
        if len(history) >= self.max_steps or any(
            token < 1 or token > len(self.vocab) for token in history
        ):
            raise ValueError("invalid decoder history")
        rows = [0, *history]
        query = self.queries[len(history), rows[-1]].astype(np.int64)
        ctx_signed = 2 * context.astype(np.int64) - 1
        ctx_sum = 2 * (
            (query[None, :, :] * self.ctx_weights).sum(axis=2) * ctx_signed[:, None]
        ).sum(axis=0)
        position_weights = [1] if not history else [1] * (len(history) - 1) + [2, 4]
        hist_sum = (
            (query[None, :, :] * self.hist_weights[rows].astype(np.int64)).sum(axis=2)
            * np.asarray(position_weights, dtype=np.int64)[:, None]
        ).sum(axis=0)
        total = ctx_sum + hist_sum + self.head_bias.astype(np.int64)
        code = sum((int(total[head] >= 0) << head) for head in range(self.heads))
        return DecodeStep(total, code, int(self.readout[rows[-1], code]))

    def generate(self, bits: ArrayLike) -> str:
        """Greedily generate and truncate the printable response."""
        history: list[int] = []
        output = ""
        for _ in range(self.max_steps):
            token = self.step(bits, history).token
            if token == 0:
                break
            history.append(token)
            output += self.vocab[token - 1]
            if len(output) >= MAX_OUTPUT:
                break
        return output[:MAX_OUTPUT]

    def save(self, path: str | Path) -> None:
        directory = Path(path)
        directory.mkdir(parents=True, exist_ok=True)
        np.savez(
            directory / "decoder.npz",
            version=np.asarray(self.version, dtype=np.uint8),
            vocab=np.asarray(self.vocab, dtype="<U6"),
            queries=self.queries,
            ctx_weights=self.ctx_weights,
            hist_weights=self.hist_weights,
            head_bias=self.head_bias,
            readout=self.readout,
            encoder=np.asarray(self.encoder),
        )

    @classmethod
    def load(cls, directory: str | Path) -> Self:
        directory_path = Path(directory)
        with np.load(directory_path / "decoder.npz", allow_pickle=False) as data:
            if int(data["version"].item()) != 3:
                raise ValueError("unsupported bilinear decoder version")
            expected = str(data["encoder"].item())
            actual = sha256(directory_path / "encoder.npz")
            if expected != actual:
                raise ValueError("decoder and encoder weights do not match")
            return cls(
                tuple(str(token) for token in data["vocab"].tolist()),
                data["queries"],
                data["ctx_weights"],
                data["hist_weights"],
                data["head_bias"],
                data["readout"],
                expected,
                version=3,
            )
