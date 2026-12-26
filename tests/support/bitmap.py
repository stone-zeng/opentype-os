"""Independent bitmap encoding and pixel helpers for display tests."""

from tests.support.fonts import Machine
from tests.support.terminal import shape

ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def encoded(palette: tuple[int, int, int], rows: list[str]) -> str:
    """Independently encode palette and two 8 × 8 bit planes for disk."""
    assert len(palette) == 3 and len(rows) == 8 and all(len(row) == 8 for row in rows)
    values = {".": 0, "#": 1, "1": 1, "2": 2, "3": 3}
    planes = []
    for bit in (0, 1):
        nibbles = []
        for row in rows:
            for half in (row[:4], row[4:]):
                value = 0
                for char in half:
                    value = value * 2 + ((values[char] >> bit) & 1)
                nibbles.append(value)
        digits = []
        for i in range(0, 15, 3):
            a, b, c = nibbles[i : i + 3]
            digits.extend((ALPHABET[a * 4 + (b >> 2)], ALPHABET[c * 4 + (b & 3)]))
        digits.append(ALPHABET[nibbles[15]])
        planes.append("".join(digits))
    result = "!" + "".join(f"{color:02X}" for color in palette) + "".join(planes)
    assert len(result) == 29
    return result


def rows(first: str) -> list[str]:
    return [first, *(["........"] * 7)]


def variable(*pattern: str) -> str:
    grid = [*pattern, *(["........"] * (8 - len(pattern)))]
    return "!V00000" + encoded((0, 0, 0), grid)[7:]


def pixel_ids(machine: Machine, program: str, prefix: str = "tty.ink.paint.dot") -> list[int]:
    return [
        int(name.removeprefix(prefix))
        for name, *_ in shape(machine, program)
        if name.startswith(prefix)
    ]


def first_row(first: int, second: int) -> list[int]:
    return [first, 272, second] + [256] * 61
