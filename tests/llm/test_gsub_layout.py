from itertools import product

import numpy as np
import pytest

from src.font.ot import Assembler
from src.llm import tokenizer
from src.llm.compact import CHUNK_SIZE
from src.llm.gsub.arithmetic import HeadReduction
from src.llm.gsub.layout import (
    LANE_COUNT,
    attention_budget,
    build_input,
    install_state,
    install_threshold,
    stage_chunks,
)
from src.llm.reference import Reference
from tests.support.fonts import GSUBFont

START, END, INVALID = "\ue000", "\ue001", "\ue002"
ASCII = {chr(code): f"ascii.{code}" for code in range(32, 127)}
BOUNDARY_INPUTS = ("", "A", "abcdefgh", "abcdefghi", "0123456789abcdefghijklmnopqrstuvwxy")


def record(text):
    return START + text + END


def make_input_font(*, pack_state):
    assembler = Assembler()
    cmap = {START: "start", END: "end", INVALID: "invalid", **ASCII}
    for glyph in cmap.values():
        assembler.glyph(glyph, width=600, internal=False)
    lanes = build_input(assembler, trigger="start", end="end", owned=ASCII)
    if pack_state:
        states = install_state(assembler, lanes.trits, lanes.state_start, lanes.bos)
        return GSUBFont(assembler, cmap).shape_text, lanes, states
    return GSUBFont(assembler, cmap).shape_text, lanes


@pytest.fixture(scope="module")
def input_font():
    return make_input_font(pack_state=False)


@pytest.fixture(scope="module")
def packed_input_font():
    return make_input_font(pack_state=True)


def expected(text, lanes):
    result = ["start"]
    for pos, char in enumerate(text):
        result.extend(
            (ASCII[char], lanes.tokens[pos][tokenizer.encode(char, 1)[0]], lanes.masks[pos][1])
        )
    result.append("end")
    for pos in range(len(text), LANE_COUNT):
        result.extend((lanes.tokens[pos][tokenizer.PAD], lanes.masks[pos][0]))
    result.extend(pair[int(len(text) > i * CHUNK_SIZE)] for i, pair in enumerate(lanes.chunks))
    return result + [lanes.state_start] + [trit[0] for trit in lanes.trits] + [lanes.bos]


@pytest.mark.parametrize("text", BOUNDARY_INPUTS)
def test_input_state_composition(packed_input_font, text):
    shape, lanes, states = packed_input_font
    actual, buffer = shape(record(text))
    combined = expected(text, lanes)
    combined[combined.index(lanes.state_start)] = states[364]
    assert actual == combined
    assert actual[-8:] == [states[364], *(trit[0] for trit in lanes.trits), lanes.bos]
    assert sum(p.x_advance for p in buffer.glyph_positions) == (len(text) + 2) * 600


@pytest.mark.parametrize("text", BOUNDARY_INPUTS)
def test_boundary_inputs(input_font, text):
    shape, lanes = input_font
    actual, buffer = shape(record(text))
    assert actual == expected(text, lanes)
    assert sum(p.x_advance for p in buffer.glyph_positions) == (len(text) + 2) * 600


def test_order_and_ascii_extremes(input_font):
    shape, lanes = input_font
    for text in (" A~!", "ab", "ba", "      "):
        actual, _ = shape(record(text))
        assert actual == expected(text, lanes)


def test_all_printable_ascii(input_font):
    shape, lanes = input_font
    chars = "".join(ASCII)
    for start in range(0, len(chars), 35):
        text = chars[start : start + 35]
        assert shape(record(text))[0] == expected(text, lanes)


def test_all_lengths_match_reference_input_layout(input_font):
    shape, lanes = input_font

    class InputCapture(Reference):
        def _layer(self, x, valid, *args):
            self.inputs.append((x.copy(), valid.copy()))
            return x

        def _linear(self, x, name):
            return np.zeros((len(x), 6))

    config = {
        "vocab": tokenizer.VOCAB,
        "enc_len": 35,
        "chunk_size": 8,
        "context_size": 6,
        "fake_quant": False,
        "enc_heads": 4,
        "enc_key": 16,
        "enc_value": 4,
    }
    weights = {
        "encoder.token_embedding.weight": np.arange(tokenizer.VOCAB)[:, None],
        "encoder.trit_embedding.weight": np.zeros((18, 1)),
        "encoder.position_embedding.weight": np.arange(14)[:, None] * 1000,
    }
    reference = InputCapture(config, weights)
    alphabet = "abcdefghijklmnopqrstuvwxyz012345678"
    for length in range(36):
        prompt = alphabet[:length]
        actual, _ = shape(record(prompt))
        token_ids = tokenizer.encode(prompt, 35) + [tokenizer.PAD] * (LANE_COUNT - length)
        reference.inputs = []
        reference.encode(np.array([token_ids[:35]]))
        for pos, token_id in enumerate(token_ids):
            assert lanes.tokens[pos][token_id] in actual
            assert lanes.masks[pos][int(token_id != tokenizer.PAD)] in actual
            x, valid = reference.inputs[pos // CHUNK_SIZE]
            position = 6 + pos % CHUNK_SIZE
            assert x[0, position, 0] == token_id + 1000 * position
            assert valid[0, position] == (token_id != tokenizer.PAD)
        for chunk in range(LANE_COUNT // CHUNK_SIZE):
            active = any(token_ids[chunk * CHUNK_SIZE : (chunk + 1) * CHUNK_SIZE])
            assert lanes.chunks[chunk][int(active)] in actual
            assert reference.inputs[chunk][1][0, :6].all()
        assert actual[-8:] == [lanes.state_start, *(trit[0] for trit in lanes.trits), lanes.bos]


def test_unmapped_character_is_not_a_valid_input_glyph(input_font):
    shape, lanes = input_font
    actual, _ = shape(record("a\u0378b"))
    assert actual == ["start", "ascii.97", ".notdef", "ascii.98", "end"]
    assert lanes.state_start not in actual


def test_several_records_with_invalid_input_between(input_font):
    shape, lanes = input_font
    text = record("abc") + record("x" * 36) + record("")
    actual, _ = shape(text)
    assert actual == (
        expected("abc", lanes) + ["start"] + [ASCII["x"]] * 36 + ["end"] + expected("", lanes)
    )


@pytest.mark.parametrize("text", ("a" * 36, "a" + INVALID + "b", "a" * 35 + INVALID))
def test_invalid_sequences_do_not_create_lanes(input_font, text):
    shape, _ = input_font
    actual, _ = shape(record(text))
    assert actual == ["start", *(ASCII.get(c, "invalid") for c in text), "end"]


def test_missing_or_wrong_marker(input_font):
    shape, _ = input_font
    for text, expected_names in [
        ("abc" + END, [ASCII[c] for c in "abc"] + ["end"]),
        (START + "abc", ["start"] + [ASCII[c] for c in "abc"]),
        (INVALID + "abc" + END, ["invalid"] + [ASCII[c] for c in "abc"] + ["end"]),
    ]:
        assert shape(text)[0] == expected_names


def test_invalid_configuration():
    for bad in ({}, {**ASCII, "A": ASCII["B"]}):
        with pytest.raises(ValueError):
            build_input(Assembler(), trigger="start", end="end", owned=bad)
    with pytest.raises(ValueError):
        build_input(Assembler(), trigger="start", end="start", owned=ASCII)
    for start, end, mapping in [
        (".notdef", "end", ASCII),
        ("start", ".notdef", ASCII),
        ("start", "end", {**ASCII, "A": ".notdef"}),
    ]:
        with pytest.raises(ValueError, match="notdef"):
            build_input(Assembler(), trigger=start, end=end, owned=mapping)
    with pytest.raises(ValueError):
        build_input(Assembler(), trigger="llm.input.armed", end="end", owned=ASCII)
    assembler = Assembler()
    assembler.glyph("start")
    with pytest.raises(ValueError):
        build_input(assembler, trigger="start", end="end", owned=ASCII)
    assembler = Assembler()
    build_input(assembler, trigger="start", end="end", owned=ASCII)
    with pytest.raises(ValueError):
        build_input(assembler, trigger="start", end="end", owned=ASCII)


@pytest.fixture(scope="module")
def packing():
    assembler = Assembler()
    trits = [{v: assembler.glyph(f"trit.{i}.{v}") for v in (-1, 0, 1)} for i in range(6)]
    trigger, end, other = [assembler.glyph(name) for name in ("trigger", "end", "other")]
    states = install_state(assembler, trits, trigger, end)
    assert len(assembler.glyphs) == 1 + 18 + 3 + sum(3**i for i in range(1, 7))
    return trits, trigger, end, other, states, GSUBFont(assembler).shape


def test_all_states_and_retained_glyphs(packing):
    trits, trigger, end, other, states, shape = packing
    assert len(states) == len(set(states.values())) == 729
    for values in product((-1, 0, 1), repeat=6):
        n = tokenizer.state_id(values)
        glyphs = [trits[i][v] for i, v in enumerate(values)]
        assert shape([other, trigger, *glyphs, end, other]) == [
            other,
            states[n],
            *glyphs,
            end,
            other,
        ]


def test_malformed_sequences_do_not_pack(packing):
    trits, trigger, end, other, _, shape = packing
    valid = [trits[i][0] for i in range(6)]
    cases = [[trigger, *valid[:i], end] for i in range(6)]
    cases += [[trigger, *valid], [trigger, *valid, other], [*valid, end]]
    cases += [[trigger, *valid[:i], other, *valid[i + 1 :], end] for i in range(6)]
    cases += [[trigger, valid[1], valid[0], *valid[2:], end], [trigger, *valid, valid[0], end]]
    for glyphs in cases:
        assert shape(glyphs) == glyphs


def test_swapping_values_changes_position_weight(packing):
    trits, trigger, end, _, states, shape = packing
    a = [-1, 1, 0, 0, 0, 0]
    b = [1, -1, 0, 0, 0, 0]
    for values in (a, b):
        glyphs = [trits[i][v] for i, v in enumerate(values)]
        n = tokenizer.state_id(values)
        assert shape([trigger, *glyphs, end])[0] == states[n]
    assert states[tokenizer.state_id(a)] != states[tokenizer.state_id(b)]


def test_multiple_sequences_pack_independently(packing):
    trits, trigger, end, other, states, shape = packing
    first = [trits[i][-1] for i in range(6)]
    second = [trits[i][1] for i in range(6)]
    run = [trigger, *first, end, other, trigger, *second, end]
    assert shape(run) == [states[0], *first, end, other, states[728], *second, end]


def test_state_rejects_invalid_setup():
    assembler = Assembler()
    values = {v: assembler.glyph(f"trit.{v}") for v in (-1, 0, 1)}
    trigger, end = assembler.glyph("trigger"), assembler.glyph("end")
    before = set(assembler.glyphs)
    for maps, start, stop in [
        ([values] * 5, trigger, end),
        ([values] * 5 + [{-1: "a", 0: "b"}], trigger, end),
        ([values] * 6, trigger, trigger),
        ([values] * 6, values[0], end),
        ([values] * 6, trigger, "missing"),
        ([values] * 5 + [{-1: values[0], 0: values[0], 1: values[1]}], trigger, end),
    ]:
        with pytest.raises(ValueError):
            install_state(assembler, maps, start, stop)
        assert set(assembler.glyphs) == before


def test_all_q5_values_threshold_to_trits():
    assembler = Assembler()
    values = {
        value: assembler.glyph(f"value.{value}", internal=False) for value in range(-127, 128)
    }
    circuit = install_threshold(assembler, values)
    shape = GSUBFont(assembler).shape
    for value, source in values.items():
        result = -1 if value <= -16 else 1 if value >= 16 else 0
        assert shape([source]) == [circuit.trits[result]]


def test_encoder_budget_counts_ordered_sources_and_heads():
    budget = attention_budget()
    assert budget.source_options == (3,) * 6 + (95,) * 8
    assert budget.qk_pairs_per_head == 18 * 778
    assert budget.qk_pairs_all_heads == 56_016
    assert budget.compact_pairs_all_heads == 4 * 95 * 113


def test_compact_final_pass_reuses_all_729_output_glyphs():
    assembler = Assembler()
    for name in ["start", "end", *ASCII.values()]:
        assembler.glyph(name, internal=False)
    staged = stage_chunks(assembler, "start", "end", ASCII, "llm")
    reduction = HeadReduction(assembler, "llm")
    reduction.finish(staged, "end")
    shape = GSUBFont(assembler).shape
    for index, state in enumerate(reduction.codes):
        digits = [row[index // 3**i % 3] for i, row in enumerate(staged.trits)]
        assert shape([*digits, staged.stop]) == ["end", state]


def test_budget_rejects_zero_or_non_integer_dimensions():
    with pytest.raises(ValueError):
        attention_budget(heads=0)
    with pytest.raises(ValueError):
        attention_budget(token_options=1.5)
