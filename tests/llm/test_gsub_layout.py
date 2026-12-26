from itertools import product

import pytest

from src.font.ot import Assembler
from src.llm.gsub.arithmetic import HeadReduction
from src.llm.gsub.layout import check_sources, stage_chunks
from tests.support.fonts import GSUBFont

ASCII = {chr(code): f"ascii.{code}" for code in range(32, 127)}


def make_assembler():
    assembler = Assembler()
    for name in ("start", "end", "other", *ASCII.values()):
        assembler.glyph(name, internal=False)
    return assembler


def test_check_sources_requires_distinct_registered_nonempty_glyphs():
    assembler = make_assembler()
    check_sources(assembler, ["start", "end", ASCII["A"]])
    for names in (
        ["start", "start"],
        ["start", "missing"],
        ["start", ""],
        ["start", ".notdef"],
        ["start", 1],
    ):
        with pytest.raises(ValueError):
            check_sources(assembler, names)


def test_stage_chunks_stages_context_tokens_and_stop():
    assembler = make_assembler()
    staged = stage_chunks(assembler, "start", "end", ASCII, "llm")
    assert len(staged.tokens) == len(ASCII)
    assert len(staged.trits) == 6
    assert len(staged.saved) == len(ASCII)
    assert staged.stop in assembler.glyphs
    shaped = GSUBFont(assembler).shape(["start", ASCII["A"], "end"])
    assert shaped[:7] == ["start", *(row[1] for row in staged.trits)]
    assert staged.tokens[ord("A") - 32] in shaped
    assert shaped[-1] == staged.stop


def test_stage_chunks_consumes_sources_when_requested():
    assembler = make_assembler()
    staged = stage_chunks(assembler, "start", "end", ASCII, "llm", consume=True)
    assert staged.saved == {}
    shaped = GSUBFont(assembler).shape(["start", ASCII["A"], ASCII["B"], "end"])
    assert ASCII["A"] not in shaped
    assert ASCII["B"] not in shaped
    assert staged.tokens[ord("A") - 32] in shaped
    assert staged.tokens[ord("B") - 32] in shaped
    assert shaped[-1] == staged.stop


@pytest.mark.parametrize(
    "source", [["start", "end"], ["start", ASCII["A"]], ["start", ASCII["A"], "other", "end"]]
)
def test_stage_chunks_leaves_incomplete_records_untouched(source):
    assembler = make_assembler()
    stage_chunks(assembler, "start", "end", ASCII, "llm")
    shaped = GSUBFont(assembler).shape(source)
    if source[-1] != "end" or "other" in source:
        assert shaped == source
    else:
        assert shaped[-1] == "llm.stop"


def test_compact_intermediate_codes_keep_capacity_and_position_trits():
    assembler = make_assembler()
    staged = stage_chunks(assembler, "start", "end", ASCII, "llm")
    reduction = HeadReduction(assembler, "llm")
    assert len(reduction.codes) == 3**4
    reduction.finish(staged, "end")
    shape = GSUBFont(assembler).shape
    for digits in product(*staged.trits):
        assert shape([*digits, staged.stop]) == [*digits, "end"]


def test_stage_chunks_rejects_invalid_owned_mapping():
    assembler = make_assembler()
    with pytest.raises(ValueError):
        stage_chunks(assembler, "start", "end", {**ASCII, "A": ASCII["B"]}, "llm")
    with pytest.raises(ValueError):
        stage_chunks(assembler, "start", "start", ASCII, "llm")
