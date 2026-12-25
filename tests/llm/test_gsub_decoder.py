"""HarfBuzz tests for the single-step GSUB decoder."""

from copy import deepcopy
from dataclasses import replace
from io import BytesIO
from itertools import product

import numpy as np
import pytest

from src import ROOT
from src.font.ot import Assembler
from src.font.packing import inspect
from src.llm import tokenizer
from src.llm.compact import (
    BOS_INDEX,
    DEC_HEADS,
    DEC_SOURCES,
    KEY_DIM,
    MAX_OUTPUT,
    READOUT_ROWS,
    CompactDecoder,
    context_ids,
)
from src.llm.gsub.decoder import install_decoder
from tests.support.fonts import GSUBFont


def random_model(seed):
    rng = np.random.default_rng(seed)

    def binary(shape):
        return rng.choice(np.array([-1, 1], dtype=np.int8), size=shape)

    return CompactDecoder(
        binary((MAX_OUTPUT, READOUT_ROWS, DEC_HEADS, KEY_DIM)),
        binary((DEC_SOURCES, DEC_HEADS, KEY_DIM)),
        binary((DEC_SOURCES, DEC_HEADS)),
        rng.integers(
            tokenizer.EOS, tokenizer.VOCAB, (READOUT_ROWS, 1 << DEC_HEADS), dtype=np.uint8
        ),
    )


def compile_model(model, *, primitives=False):
    assembler = Assembler()
    program = install_decoder(assembler, model)
    features = assembler.features["rlig"][:]

    def sliced(start, end):
        partial = deepcopy(assembler)
        partial.features["rlig"] = features[start:end]
        return GSUBFont(partial)

    pre_sign = sliced(0, program.stages["sums"])
    if primitives:
        contribution = sliced(program.stages["pairs"], program.stages["pairs"] + 1)
        return program, GSUBFont(assembler), pre_sign, contribution
    return program, GSUBFont(assembler), pre_sign


def check_sums(program, font, model, records):
    source, expected = [], []
    for trits, prefix in records:
        source.extend(program.glyphs(trits, tokenizer.encode(prefix, MAX_OUTPUT - 1)))
        expected.extend(model.step(trits, prefix).sums.tolist())
    shaped = font.shape(source)
    low = [int(g.rsplit(".", 1)[1]) for g in shaped if g.startswith("llm.decoder.sum.low.last.")]
    high = [int(g.rsplit(".", 1)[1]) for g in shaped if g.startswith("llm.decoder.sum.high.last.")]
    assert [32 * (h - 16) + lo % 32 for h, lo in zip(high, low, strict=True)] == expected


def check_records(program, font, model, records):
    source, expected = [], []
    for trits, prefix in records:
        tokens = tokenizer.encode(prefix, MAX_OUTPUT - 1)
        glyphs = program.glyphs(trits, tokens)
        result = model.step(trits, prefix)
        source.extend(glyphs)
        expected.extend([*glyphs[:-1], program.output[result.token], glyphs[-1]])
    assert font.shape(source) == expected


@pytest.fixture(scope="module")
def frozen():
    model = CompactDecoder.load(ROOT / "assets/llm")
    return model, *compile_model(model, primitives=True)


@pytest.fixture(scope="module")
def random_font():
    model = random_model(42)
    return model, *compile_model(model)


def test_frozen_model_prefix_lengths_and_adjacent_records(frozen):
    model, program, font, pre_sign, _ = frozen
    records = []
    for length in range(MAX_OUTPUT):
        trits = tokenizer.state_trits((length * 47) % 729)
        # These are arbitrary valid prefixes, independent of greedy output.
        prefix = ("A0 ?z;~" * 3)[:length]
        records.append((trits, prefix))
        check_records(program, font, model, [(trits, prefix)])
    check_records(program, font, model, records)
    check_sums(program, pre_sign, model, records)


def test_all_contexts_and_all_history_lengths(random_font):
    model, program, font, pre_sign = random_font
    records = []
    for state in range(729):
        length = state % MAX_OUTPUT
        prefix = "".join(chr(32 + ((state * 17 + i * 29) % 95)) for i in range(length))
        records.append((tokenizer.state_trits(state), prefix))
    check_records(program, font, model, records)
    check_sums(program, pre_sign, model, records)


def test_zero_sums_use_nonnegative_tie_bit_and_explicit_eos():
    model = random_model(17)
    values = np.ones_like(model.values)
    trits, prefix = (0,) * 6, ""
    values[[*context_ids(trits)[-2:], BOS_INDEX]] = -1
    zero = replace(
        model, queries=np.ones_like(model.queries), keys=np.ones_like(model.keys), values=values
    )
    step = zero.step(trits, prefix)
    assert tuple(step.sums) == (0,) * DEC_HEADS
    assert step.code == (1 << DEC_HEADS) - 1
    program, font, pre_sign = compile_model(zero)
    check_records(program, font, zero, [(trits, prefix)])
    check_sums(program, pre_sign, zero, [(trits, prefix)])

    eos = replace(model, readout=np.full_like(model.readout, tokenizer.EOS))
    step = eos.step(trits, "")
    assert step.token == tokenizer.EOS
    program, font, _ = compile_model(eos)
    check_records(program, font, eos, [(trits, "")])


def test_input_record_is_model_independent(frozen, random_font):
    _, a, *_ = frozen
    _, b, *_ = random_font
    context = (-1, 0, 1, -1, 0, 1)
    tokens = tuple(tokenizer.encode("A0 ?z", MAX_OUTPUT - 1))
    # Input records do not depend on the model's weights.
    first_names = [name.removeprefix("llm.decoder.") for name in a.glyphs(context, tokens)]
    second_names = [name.removeprefix("llm.decoder.") for name in b.glyphs(context, tokens)]
    assert first_names == second_names
    assert all(
        name.startswith(("start", "context.", "bos", "history.", "end.")) for name in first_names
    )


def test_decoder_validation_and_generation_boundaries(frozen, tmp_path):
    model, program, *_ = frozen
    for trits, prefix in [
        ([0] * 5, ""),
        ([2] * 6, ""),
        ([0] * 6, "x" * MAX_OUTPUT),
        ([0] * 6, "é"),
    ]:
        with pytest.raises(ValueError):
            model.step(trits, prefix)
    for trits, tokens in [
        ([0] * 5, ()),
        ([2] * 6, ()),
        ([0] * 6, (tokenizer.EOS,)),
        ([0] * 6, (tokenizer.VOCAB,)),
        ([0] * 6, (tokenizer.FIRST,) * MAX_OUTPUT),
    ]:
        with pytest.raises(ValueError):
            program.glyphs(trits, tokens)

    for name in ("queries", "keys", "values", "readout"):
        with pytest.raises(ValueError, match=name):
            replace(model, **{name: np.zeros_like(getattr(model, name))})

    (tmp_path / "decoder.npz").write_bytes((ROOT / "assets/llm/decoder.npz").read_bytes())
    (tmp_path / "encoder.npz").write_bytes(b"other encoder")
    with pytest.raises(ValueError, match="do not match"):
        CompactDecoder.load(tmp_path)
    np.savez(tmp_path / "decoder.npz", version=0)
    with pytest.raises(ValueError, match="version"):
        CompactDecoder.load(tmp_path)

    eos = replace(model, readout=np.full_like(model.readout, tokenizer.EOS))
    assert eos.generate([1] * 6) == ""
    token = tokenizer.encode("[", 1)[0]
    full = replace(model, readout=np.full_like(model.readout, token))
    assert full.generate([1] * 6) == "[" * MAX_OUTPUT


def test_extreme_positive_and_negative_sums():
    model = random_model(0)
    queries = np.ones_like(model.queries)
    keys = np.ones_like(model.keys)
    values = np.ones_like(model.values)
    for sign in (-1, 1):
        constant = replace(model, queries=queries, keys=keys, values=values * sign)
        trits, prefix = (0,) * 6, "~" * 15
        assert tuple(constant.step(trits, prefix).sums) == (512 * sign,) * DEC_HEADS
        program, font, pre_sign = compile_model(constant)
        records = [(trits, prefix), (trits, "")]
        check_records(program, font, constant, records)
        check_sums(program, pre_sign, constant, records)


def test_contributions_fold_readout_and_capacity(frozen):
    model, program, font, _, contribution = frozen
    capacity = inspect(BytesIO(font.font.face.blob.data))
    assert capacity.lookup_head_bytes <= 1316
    assert capacity.glyphs <= 3979
    assert capacity.gsub_bytes <= 961092
    assert capacity.referenced_subtables <= 1949

    source, expected = [], []
    for key, value, weight, query in product(range(16), (-1, 1), (1, 2, 4), range(16)):
        score = KEY_DIM - 2 * (key ^ query).bit_count()
        result = value * weight * (1 << (KEY_DIM // 2 + score // 2))
        source.extend(
            (program.start, f"llm.decoder.kv.{key}.{value}.{weight}", f"llm.decoder.query.{query}")
        )
        expected.extend((program.start, (program.last if weight == 4 else program.terms)[result]))
    assert contribution.shape(source) == expected

    source, expected = [], []
    for code in range(1 << DEC_HEADS):
        source.extend((program.start, *(program.bits[(code >> h) & 1] for h in range(DEC_HEADS))))
        expected.extend((program.start, program.codes[code]))
    assert font.shape(source) == expected

    source, expected = [], []
    for row, code in product(range(READOUT_ROWS), range(1 << DEC_HEADS)):
        source.extend((program.start, f"llm.decoder.prev.{row}", program.codes[code]))
        expected.extend((program.start, program.output[int(model.readout[row, code])]))
    assert font.shape(source) == expected
