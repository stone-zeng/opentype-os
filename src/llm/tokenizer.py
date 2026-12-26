"""Printable ASCII token IDs shared by training, export, and inference."""

from collections.abc import Iterable
from typing import SupportsInt

PAD, BOS, EOS = 0, 1, 2
FIRST = 3
VOCAB = 98


def encode(text: str, limit: int) -> list[int]:
    """Encode a prompt or answer, rejecting unsupported or overlong input."""
    if not isinstance(text, str):
        raise TypeError("text must be a string")
    if len(text) > limit:
        raise ValueError(f"text exceeds {limit} characters")
    if any(not 32 <= ord(c) <= 126 for c in text):
        raise ValueError("only printable ASCII is supported")
    return [ord(c) - 32 + FIRST for c in text]


def decode(tokens: Iterable[SupportsInt]) -> str:
    """Decode until EOS or PAD. BOS and out-of-range tokens are invalid."""
    result = []
    for token in tokens:
        token = int(token)
        if token in (EOS, PAD):
            break
        if not FIRST <= token < VOCAB:
            raise ValueError(f"invalid output token {token}")
        result.append(chr(token - FIRST + 32))
    return "".join(result)


def state_id(trits: Iterable[SupportsInt]) -> int:
    """Pack six ordered ternary symbols into a number from 0 to 728."""
    values = list(map(int, trits))
    if len(values) != 6 or any(v not in (-1, 0, 1) for v in values):
        raise ValueError("expected six trits in {-1, 0, 1}")
    return sum((v + 1) * 3**i for i, v in enumerate(values))


def state_trits(value: int) -> list[int]:
    if not isinstance(value, int) or not 0 <= value < 729:
        raise ValueError("state must be in [0, 728]")
    return [value // 3**i % 3 - 1 for i in range(6)]
