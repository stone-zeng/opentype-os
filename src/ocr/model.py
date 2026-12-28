"""Integer reference for the GSUB digit classifier."""

from dataclasses import dataclass
from pathlib import Path
from typing import Self

import numpy as np
from numpy.typing import ArrayLike, NDArray

from src import ROOT
from src.display.bitmap.axis import LEVELS

ASSETS = ROOT / "assets/ocr"


def nibbles(pixels: ArrayLike) -> NDArray[np.int64]:
    """Pack binary 8 × 8 images as sixteen row-major, MSB-first nibbles."""
    bits = np.asarray(pixels)
    if bits.shape[-2:] != (8, 8) or not np.all((bits == 0) | (bits == 1)):
        raise ValueError("expected binary 8 × 8 images")
    return bits.astype(np.int64, copy=False).reshape(*bits.shape[:-2], 16, 4) @ np.array(
        [8, 4, 2, 1]
    )


@dataclass(frozen=True)
class DigitModel:
    weights: NDArray[np.int8]
    bias: NDArray[np.int8]

    def __post_init__(self) -> None:
        for field, shape, limit in ((self.weights, (16, 16, 10), 4), (self.bias, (10,), 16)):
            if field.shape != shape or field.dtype != np.int8:
                raise ValueError("invalid digit model tensor")
            if np.any(field < -limit) or np.any(field > limit):
                raise ValueError("digit model parameter out of range")

    @classmethod
    def load(cls, path: Path = ASSETS / "weights.npz") -> Self:
        with np.load(path, allow_pickle=False) as data:
            return cls(data["weights"], data["bias"])

    def scores(self, values: ArrayLike) -> NDArray[np.int64]:
        """Return exact per-class scores for one or more packed bitmaps."""
        v = np.asarray(values)
        if v.shape[-1:] != (16,) or v.dtype.kind not in "iu" or np.any((v < 0) | (v > 15)):
            raise ValueError("expected sixteen nibbles")
        return self.bias + self.weights[np.arange(16), v].sum(axis=-2, dtype=np.int64)

    def predict(
        self, first: ArrayLike, second: ArrayLike | None = None, level: int | None = None
    ) -> int:
        """Classify one glyph. Color planes use union, masters interpolate scores."""
        if level is None:
            values = first if second is None else np.bitwise_or(first, second)
            scores = self.scores(values)
        else:
            if second is None or not isinstance(level, int) or not 0 <= level <= LEVELS:
                raise ValueError("expected two masters and a level in 0..16")
            scores = (LEVELS - level) * self.scores(first) + level * self.scores(second)
        if scores.ndim != 1:
            raise ValueError("expected one glyph")
        return int(np.argmax(scores))
