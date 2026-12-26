"""Deterministic integer primitives for a fixed-point reference model."""

import math
import operator
from typing import SupportsIndex, cast

import numpy as np
from numpy.typing import ArrayLike, NDArray

_I64 = np.iinfo(np.int64)
_I16 = np.iinfo(np.int16)


def _positive_int(value: SupportsIndex, name: str) -> int:
    try:
        value = operator.index(value)
    except TypeError as exc:
        raise ValueError(f"{name} must be a positive integer") from exc
    if value <= 0 or value > _I64.max:
        raise ValueError(f"{name} must be a positive int64 integer")
    return value


def _integers(value: ArrayLike, name: str) -> NDArray[np.int64]:
    array = np.asarray(value)
    if array.dtype.kind not in "iu":
        raise ValueError(f"{name} must contain integers")
    if array.dtype.kind == "u" and array.size and np.max(array) > _I64.max:
        raise OverflowError(f"{name} exceeds int64")
    return array.astype(np.int64, copy=False)


def div_round(n: ArrayLike, d: ArrayLike) -> NDArray[np.int64] | np.int64:
    """Divide integers with broadcasting, rounding nearest with ties away from zero.

    The denominator must be strictly positive. Inputs and output use int64.
    """
    n, d = np.broadcast_arrays(_integers(n, "n"), _integers(d, "d"))
    if np.any(d <= 0):
        raise ValueError("d must be positive")
    quotient = np.floor_divide(n, d)
    remainder = np.remainder(n, d)
    threshold = d // 2
    increment = np.where(n < 0, remainder > threshold, remainder >= d - threshold)
    return quotient + increment.astype(np.int64)


def quantize(
    x: ArrayLike, scale: int = 128, bits: int = 8
) -> NDArray[np.int8 | np.int16] | np.int8 | np.int16:
    """Quantize real values by scale, ties away from zero, saturating to int8 or int16."""
    scale = _positive_int(scale, "scale")
    if bits not in (8, 16):
        raise ValueError("bits must be 8 or 16")
    try:
        values = np.asarray(x, dtype=np.float64)
    except (TypeError, ValueError) as exc:
        raise ValueError("x must contain real numbers") from exc
    if not np.all(np.isfinite(values)):
        raise ValueError("x must contain finite values")
    limits = np.iinfo(np.int8 if bits == 8 else np.int16)
    # Clip before multiplication to avoid floating point overflow on large inputs.
    values = np.clip(values, limits.min / scale, limits.max / scale) * scale
    rounded = np.copysign(np.floor(np.abs(values) + 0.5), values)
    return np.clip(rounded, limits.min, limits.max).astype(limits.dtype)


def linear(
    x: ArrayLike, w: ArrayLike, b: ArrayLike | None = None, scale: int = 128
) -> NDArray[np.int16]:
    """Apply a q7-style linear layer, returning saturated signed int16 values.

    x is [..., in], w is [in, out], and optional b is [out] in the
    output's 1/scale units. Products accumulate in int64, then division by
    scale rounds nearest with ties away from zero before adding the bias.
    A possible int64 accumulation overflow raises OverflowError.
    """
    scale = _positive_int(scale, "scale")
    x, w = _integers(x, "x"), _integers(w, "w")
    if x.ndim < 1 or w.ndim != 2 or x.shape[-1] != w.shape[0]:
        raise ValueError("x must be [..., in] and w must be [in, out]")
    if b is not None:
        b = _integers(b, "b")
        if b.ndim != 1 or b.shape[0] != w.shape[1]:
            raise ValueError("b must have shape [out]")
    max_x = max((abs(int(v)) for v in x.flat), default=0)
    max_w = max((abs(int(v)) for v in w.flat), default=0)
    if max_x * max_w * w.shape[0] > _I64.max:
        raise OverflowError("linear accumulation may exceed int64")
    out = cast(NDArray[np.int64], div_round(np.matmul(x, w), scale))
    if b is not None:
        # Python integers avoid overflow while applying even extreme biases.
        biases = np.broadcast_to(b, out.shape)
        out = np.asarray(
            [
                max(_I16.min, min(_I16.max, int(v) + int(bias)))
                for v, bias in zip(out.flat, biases.flat, strict=True)
            ],
            dtype=np.int16,
        ).reshape(out.shape)
        return out
    return np.clip(out, _I16.min, _I16.max).astype(np.int16)


def rmsnorm(x: ArrayLike, scale: int = 128, eps: int = 1) -> NDArray[np.int16]:
    """Normalize the last axis of integer q7-style input and return signed int16.

    The denominator is isqrt(floor(sum(x*x)/width) + eps), calculated
    exactly with Python integers. Each x*scale/denominator rounds nearest,
    ties away from zero, then saturates to int16. eps is in squared integer units.
    """
    scale = _positive_int(scale, "scale")
    try:
        eps = operator.index(eps)
    except TypeError as exc:
        raise ValueError("eps must be a nonnegative integer") from exc
    if eps < 0:
        raise ValueError("eps must be a nonnegative integer")
    x = _integers(x, "x")
    if x.ndim == 0 or x.shape[-1] == 0:
        raise ValueError("x must have a nonempty last axis")
    result = np.empty(x.shape, dtype=np.int16)
    for source, target in zip(
        x.reshape(-1, x.shape[-1]), result.reshape(-1, x.shape[-1]), strict=True
    ):
        denominator = math.isqrt(sum(int(v) ** 2 for v in source) // len(source) + eps)
        if denominator == 0:
            raise ValueError("RMS denominator is zero")
        for i, value in enumerate(source):
            numerator = int(value) * scale
            magnitude = (abs(numerator) + denominator // 2) // denominator
            rounded = -magnitude if numerator < 0 else magnitude
            target[i] = max(_I16.min, min(_I16.max, rounded))
    return result


# Sample exp(-x) at 1/256 intervals through x=16, using Q30 weights.
_EXP_LUT = np.rint(np.exp(-np.arange(4097, dtype=np.float64) / 256) * (1 << 30)).astype(np.int64)


def softmax(
    scores: ArrayLike,
    mask: ArrayLike | None = None,
    scale: int = 128,
    table: ArrayLike | None = None,
) -> NDArray[np.int64]:
    """Return int64 probabilities in units of 1/scale along the last axis.

    Score integers also use units of 1/scale. Differences from the valid
    maximum are clamped to [-16, 0] and rounded to the nearest 1/256 for a
    Q30 exponential lookup. Largest remainders receive the residual units,
    with lower indices breaking ties. True mask entries are valid, and every
    row must contain at least one valid entry. The output sums exactly to scale.
    """
    scale = _positive_int(scale, "scale")
    table = _EXP_LUT if table is None else _integers(table, "table")
    if table.shape != (4097,) or np.any(table <= 0):
        raise ValueError("exponential table must contain 4097 positive integers")
    scores = _integers(scores, "scores")
    if scores.ndim == 0 or scores.shape[-1] == 0:
        raise ValueError("scores must have a nonempty last axis")
    if mask is None:
        valid = np.ones(scores.shape, dtype=bool)
    else:
        valid = np.asarray(mask)
        if valid.dtype.kind != "b":
            raise ValueError("mask must be boolean")
        try:
            valid = np.broadcast_to(valid, scores.shape)
        except ValueError as exc:
            raise ValueError("mask must broadcast to scores") from exc
    result = np.zeros(scores.shape, dtype=np.int64)
    width = scores.shape[-1]
    for row, row_mask, target in zip(
        scores.reshape(-1, width), valid.reshape(-1, width), result.reshape(-1, width), strict=True
    ):
        indices = np.flatnonzero(row_mask)
        if not len(indices):
            raise ValueError("each row must contain a valid score")
        maximum = max(int(row[i]) for i in indices)
        weights = []
        for i in indices:
            difference = min(maximum - int(row[i]), 16 * scale)
            index = min(4096, (difference * 256 + scale // 2) // scale)
            weights.append(int(table[index]))
        total = sum(weights)
        shares = [divmod(weight * scale, total) for weight in weights]
        remainder = scale - sum(share for share, _ in shares)
        order = sorted(range(len(indices)), key=lambda i: (-shares[i][1], int(indices[i])))
        for i, (share, _) in enumerate(shares):
            target[indices[i]] = share
        for i in order[:remainder]:
            target[indices[i]] += 1
    return result
