"""Exercise signed GSUB reductions and isolation between adjacent lanes."""

import pytest

from src.font.ot import Assembler
from src.llm.gsub.arithmetic import install_generator_sums
from tests.support.fonts import GSUBFont


def _font(
    high_bias: int = 16,
) -> tuple[GSUBFont, dict[int, str], dict[int, str], dict[int, str], tuple[str, str], str]:
    a = Assembler()
    values = (-257, -96, -33, -32, -31, -1, 0, 1, 31, 32, 33, 96, 257)
    first = {v: a.glyph(f"first.{v}", internal=False) for v in values}
    terms = {v: a.glyph(f"term.{v}", internal=False) for v in values}
    last = {v: a.glyph(f"last.{v}", internal=False) for v in values}
    boundary = a.glyph("boundary", internal=False)
    bits = install_generator_sums(
        a,
        {g: v for v, g in terms.items()},
        {g: v for v, g in last.items()},
        {g: v for v, g in first.items()},
        "sum",
        boundaries=[boundary],
        high_bias=high_bias,
    )
    return GSUBFont(a), first, terms, last, bits, boundary


def test_signed_sums_and_boundary_isolation() -> None:
    font, first, terms, last, bits, boundary = _font()
    for x in (-96, -33, -1, 0, 1, 33, 96):
        for y in (-32, -1, 0, 1, 32):
            for z in (-33, 0, 33):
                lane = [first[x], terms[y], last[z]]
                assert font.shape(lane) == [bits[int(x + y + z >= 0)]]
                other = [first[1], terms[-1], last[0]]
                assert font.shape([*lane, boundary, *other]) == [
                    bits[int(x + y + z >= 0)],
                    boundary,
                    bits[1],
                ]


def test_high_bias_validation() -> None:
    with pytest.raises(ValueError, match="high_bias"):
        install_generator_sums(Assembler(), {}, {}, {}, "bad", high_bias=15)


def test_extended_range_sums() -> None:
    font, first, terms, last, bits, _ = _font(high_bias=32)
    for x, y, z in [(-257, -257, -257), (257, 257, 257), (-257, 257, -1), (-257, 257, 0)]:
        assert font.shape([first[x], terms[y], last[z]]) == [bits[int(x + y + z >= 0)]]
