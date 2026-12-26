from src.font.ot import Assembler
from src.llm.compact import MAX_SUM
from src.llm.gsub.arithmetic import HeadReduction
from tests.support.fonts import GSUBFont


def test_shared_normalization_both_ties_and_all_reachable_masses():
    assembler = Assembler()
    reduction = HeadReduction(assembler, "llm")
    reduction.attention()
    shape = GSUBFont(assembler).shape
    for denominator in range(1, MAX_SUM + 1):
        for mass in range(denominator + 1):
            numerator = 2 * mass - denominator
            digit = 0 if 4 * numerator < -denominator else 2 if 4 * numerator >= denominator else 1
            row = [reduction.totals[mass]] * 4 + [reduction.totals[denominator]]
            assert shape(row) == [reduction.codes[digit * (1 + 3 + 9 + 27)]]


def test_head_reduction_attention_and_projection_tables_are_distinct():
    assembler = Assembler()
    reduction = HeadReduction(assembler, "llm")
    assert len(reduction.codes) == 3**4
    assert len(reduction.partial) == 5
    assert len(reduction.residual) == 5
    reduction.attention()
    assert len(assembler.features["rlig"]) > 0


def test_head_reduction_codes_cover_all_ternary_digits():
    assembler = Assembler()
    reduction = HeadReduction(assembler, "llm")
    assert len(reduction.codes) == len(set(reduction.codes)) == 3**4
    assert len(reduction.running) == MAX_SUM + 1
    assert all(isinstance(glyph, str) for glyph in reduction.running)
