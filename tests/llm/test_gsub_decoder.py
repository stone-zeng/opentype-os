"""HarfBuzz tests for the GSUB decoder and complete generation."""

from collections.abc import Sequence
from copy import deepcopy
from dataclasses import replace
from io import BytesIO
from itertools import pairwise, product
from pathlib import Path

import numpy as np
import pytest
from numpy.typing import NDArray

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
    CompactEncoder,
    context_ids,
)
from src.llm.gsub.decoder import (
    DecoderProgram,
    GeneratorProgram,
    install_decoder,
    install_generator,
)
from src.llm.gsub.encoder import install_encoder
from tests.support.fonts import GSUBFont

type FrozenFixture = tuple[CompactDecoder, DecoderProgram, GSUBFont, GSUBFont, GSUBFont]
type RandomFixture = tuple[CompactDecoder, DecoderProgram, GSUBFont, GSUBFont]
type Record = tuple[Sequence[int], str]


def random_model(seed: int) -> CompactDecoder:
    rng = np.random.default_rng(seed)

    def binary(shape: tuple[int, ...]) -> NDArray[np.int8]:
        return rng.choice(np.array([-1, 1], dtype=np.int8), size=shape)

    return CompactDecoder(
        binary((MAX_OUTPUT, READOUT_ROWS, DEC_HEADS, KEY_DIM)),
        binary((DEC_SOURCES, DEC_HEADS, KEY_DIM)),
        binary((DEC_SOURCES, DEC_HEADS)),
        rng.integers(
            tokenizer.EOS, tokenizer.VOCAB, (READOUT_ROWS, 1 << DEC_HEADS), dtype=np.uint8
        ),
    )


def compile_model(model: CompactDecoder, *, primitives: bool = False):
    assembler = Assembler()
    program = install_decoder(assembler, model)
    features = assembler.features["rlig"][:]

    def sliced(start: int, end: int) -> GSUBFont:
        partial = deepcopy(assembler)
        partial.features["rlig"] = features[start:end]
        return GSUBFont(partial)

    pre_sign = sliced(0, program.stages["sums"])
    if primitives:
        contribution = sliced(program.stages["pairs"], program.stages["pairs"] + 1)
        return program, GSUBFont(assembler), pre_sign, contribution
    return program, GSUBFont(assembler), pre_sign


def check_sums(
    program: DecoderProgram, font: GSUBFont, model: CompactDecoder, records: Sequence[Record]
) -> None:
    source, expected = [], []
    for trits, prefix in records:
        source.extend(program.glyphs(trits, tokenizer.encode(prefix, MAX_OUTPUT - 1)))
        expected.extend(model.step(trits, prefix).sums.tolist())
    assert extract_sums(font.shape(source)) == expected


def extract_sums(shaped: list[str]) -> list[int]:
    low = [int(g.rsplit(".", 1)[1]) for g in shaped if g.startswith("llm.decoder.sum.low.last.")]
    high = [int(g.rsplit(".", 1)[1]) for g in shaped if g.startswith("llm.decoder.sum.high.last.")]
    return [32 * (h - 16) + lo % 32 for h, lo in zip(high, low, strict=True)]


def check_records(
    program: DecoderProgram, font: GSUBFont, model: CompactDecoder, records: Sequence[Record]
) -> None:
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


def test_freeze_model_adjacent_records(frozen: FrozenFixture):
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


def test_contexts_history_lengths(random_font: RandomFixture):
    model, program, font, pre_sign = random_font
    records = []
    for state in range(729):
        length = state % MAX_OUTPUT
        prefix = "".join(chr(32 + ((state * 17 + i * 29) % 95)) for i in range(length))
        records.append((tokenizer.state_trits(state), prefix))
    check_records(program, font, model, records)
    check_sums(program, pre_sign, model, records)


def test_zero_sums_bit_explicit_eos():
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


def test_input_record_model_indep(frozen: FrozenFixture, random_font: RandomFixture):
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


def test_decoder_valid_gen_boundaries(frozen: FrozenFixture, tmp_path: Path):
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


def test_extreme_positive_negative_sums():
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


def test_contrib_fold_readout_cap(frozen: FrozenFixture):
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


def generator_font(model: CompactDecoder, *, prune: bool = True):
    assembler = Assembler()
    program = install_generator(assembler, model, prune=prune)
    return program, GSUBFont(assembler)


def check_generation(
    program: GeneratorProgram,
    font: GSUBFont,
    model: CompactDecoder,
    contexts: Sequence[Sequence[int]],
) -> None:
    source, expected = [], []
    for context in contexts:
        source.extend(program.glyphs(context))
        expected.extend(
            program.output[t] for t in tokenizer.encode(model.generate(context), MAX_OUTPUT)
        )
    assert font.shape(source) == expected


def test_generator_freeze_pruning():
    model = CompactDecoder.load(ROOT / "assets/llm")
    contexts = [tokenizer.state_trits(i) for i in range(729)]
    for prune in (False, True):
        program, font = generator_font(model, prune=prune)
        for first in range(0, len(contexts), 13):
            check_generation(program, font, model, contexts[first : first + 13])


def test_generator_random_weights():
    model = random_model(42)
    assembler = Assembler()
    program = install_generator(assembler, model)
    partial = deepcopy(assembler)
    partial.features["rlig"] = partial.features["rlig"][: program.stages["sums"]]
    font = GSUBFont(assembler)
    contexts = [tokenizer.state_trits(i) for i in (0, 113, 364, 728)]
    check_generation(program, font, model, contexts)
    source = [glyph for context in contexts for glyph in program.glyphs(context)]
    expected = [value for context in contexts for value in model.step(context, "").sums.tolist()]
    assert extract_sums(GSUBFont(partial).shape(source)) == expected
    for invalid in ((0,) * 5, (2,) * 6, (0.0,) * 6):
        with pytest.raises(ValueError):
            program.glyphs(invalid)


def test_generator_stopping_reach_rows():
    base = random_model(642)
    contexts = [tokenizer.state_trits(i) for i in range(729)]
    by_code = {}
    for context in contexts:
        by_code.setdefault(base.step(context, "").code, context)
    assert len(by_code) >= 4
    spaced = next(
        (code, context)
        for code, context in by_code.items()
        if base.step(context, " ").code != base.step(context, " $; ").code
    )
    others = [(code, context) for code, context in by_code.items() if code != spaced[0]]
    chosen = [others[0], spaced, *others[1:3]]
    readout = np.full_like(base.readout, tokenizer.EOS)
    # Four paths stop at BOS, after punctuation, on the final step, or never.
    paths = ("", " $; ", "abcdefghijklmno", "Z" * MAX_OUTPUT)
    for (code, _), path in zip(chosen, paths, strict=True):
        if path:
            readout[0, code] = tokenizer.encode(path[0], 1)[0]
            for first, second in pairwise(path):
                row = tokenizer.encode(first, 1)[0] - tokenizer.EOS
                token = tokenizer.encode(second, 1)[0]
                if first == " ":
                    readout[row, base.step(spaced[1], " ").code] = token
                else:
                    readout[row, :] = token
    # This code never occurs at BOS for any context. Its two-hop path must
    # still be retained by the all-code closure used for pruning.
    unused_code = next(code for code in range(1 << DEC_HEADS) if code not in by_code)
    tilde, pipe = tokenizer.encode("~|", 2)
    readout[0, unused_code] = tilde
    readout[tilde - tokenizer.EOS, :] = pipe
    model = replace(base, readout=readout)
    selected = [context for _, context in chosen]
    assert [model.generate(context) for context in selected] == list(paths)
    for prune in (False, True):
        program, font = generator_font(model, prune=prune)
        # Row names retain original token indices, even when earlier rows are pruned.
        assert f"llm.decoder.prev.{tilde - tokenizer.EOS}" in font.names
        assert f"llm.decoder.prev.{pipe - tokenizer.EOS}" in font.names
        unused_row = tokenizer.encode("Q", 1)[0] - tokenizer.EOS
        assert (f"llm.decoder.prev.{unused_row}" in font.names) is (not prune)
        check_generation(program, font, model, selected * 3 + selected[:1])
        check_generation(program, font, model, [selected[3]] * 13)


def test_generator_eos_printable_rows():
    base = random_model(17)
    model = replace(base, readout=np.full_like(base.readout, tokenizer.EOS))
    program, font = generator_font(model)
    assert "llm.decoder.prev.0" in font.names
    assert "llm.decoder.prev.1" not in font.names
    check_generation(program, font, model, [(-1,) * 6, (1,) * 6])


@pytest.mark.parametrize(("consume", "full"), [(False, False), (True, False), (True, True)])
def test_encoder_generator_end_to_end(consume: bool, full: bool):
    encoder = CompactEncoder.load(ROOT / "assets/llm")
    decoder = CompactDecoder.load(ROOT / "assets/llm")
    if full:
        token = tokenizer.encode("Z", 1)[0]
        decoder = replace(decoder, readout=np.full_like(decoder.readout, token))
    assembler = Assembler()
    owned = {chr(code): f"ascii.{code}" for code in range(32, 127)}
    for glyph in ("llmStart", "llmEnd", "invalid", *owned.values()):
        assembler.glyph(glyph, width=600, internal=False)
    trits = install_encoder(assembler, owned, encoder, consume=consume)
    program = install_generator(assembler, decoder, trits=trits)
    font = GSUBFont(assembler)
    prompts = ("", "a", "two words", "~" * 35, "x" * 36, "$; !")
    prompts = prompts * 2 + ("end",)
    source, expected = [], []
    for prompt in prompts:
        glyphs = ["llmStart", *(owned[c] for c in prompt), "llmEnd"]
        source.extend(glyphs)
        if len(prompt) > 35:
            expected.extend(glyphs)
        else:
            answer = decoder.generate(encoder.encode(prompt))
            expected.extend(
                [
                    "llmStart",
                    *([] if consume else [owned[c] for c in prompt]),
                    *(program.output[t] for t in tokenizer.encode(answer, MAX_OUTPUT)),
                    "llmEnd",
                ]
            )
    assert font.shape(source) == expected
    invalid = ["llmStart", owned["a"], "invalid", owned["b"], "llmEnd"]
    assert font.shape(invalid) == invalid

    # The boundaries occupy the space and semicolon positions in an 80-cell command.
    answer = decoder.generate(encoder.encode("a"))
    reply = [program.output[t] for t in tokenizer.encode(answer, MAX_OUTPUT)]
    if full:
        assert len(reply) == MAX_OUTPUT
    wrapper = [owned[c] for c in "llm"]
    record = [*wrapper, "llmStart", owned["a"], "llmEnd"]
    output = [*wrapper, "llmStart", *([] if consume else [owned["a"]]), *reply, "llmEnd"]
    source = [owned["$"], *record * 13, owned["x"]]
    expected = [owned["$"], *output * 13, owned["x"]]
    assert len(source) == 80
    assert font.shape(source) == expected
