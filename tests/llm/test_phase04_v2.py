"""Positional v2 integer and HarfBuzz equivalence, including capacity."""

from dataclasses import replace
from io import BytesIO
from pathlib import Path

import numpy as np
import pytest

from src.font.ot import Assembler
from src.font.packing import inspect
from src.llm import tokenizer
from src.llm.compact import ASCII_COUNT, CHUNK_SIZE, CONTEXT_SIZE, HEADS, VALUE_DIM, CompactEncoder
from src.llm.gsub.decoder import install_generator
from src.llm.gsub.encoder import install_encoder
from tests.llm.test_gsub_decoder import check_records, compile_model, random_model
from tests.llm.test_gsub_encoder import input_glyphs
from tests.support.fonts import GSUBFont


def positional_model() -> CompactEncoder:
    rng = np.random.default_rng(42)
    sources = 3 * CONTEXT_SIZE + CHUNK_SIZE * ASCII_COUNT
    scores = rng.integers(-2, 2, (ASCII_COUNT, sources, HEADS), dtype=np.int8)
    q = np.arange(ASCII_COUNT)
    scores[q, 3 * CONTEXT_SIZE + 7 * ASCII_COUNT + q] = 0
    return CompactEncoder(
        scores,
        rng.choice(np.array([-1, 1], dtype=np.int8), (sources, HEADS, VALUE_DIM)),
        rng.integers(-2, 3, (HEADS, 3**VALUE_DIM, CONTEXT_SIZE), dtype=np.int8),
        rng.integers(-2, 3, (ASCII_COUNT, CONTEXT_SIZE), dtype=np.int8),
        version=2,
    )


def encoder_font(
    model: CompactEncoder, *, consume: bool = False
) -> tuple[Assembler, dict[str, str], tuple[tuple[str, ...], ...], GSUBFont]:
    assembler = Assembler()
    owned = input_glyphs(assembler, ("llmStart", "llmEnd"))
    trits = install_encoder(assembler, owned, model, consume=consume)
    return assembler, owned, trits, GSUBFont(assembler)


def test_v2_encoder_equivalence_and_order() -> None:
    model = positional_model()
    _, owned, trits, font = encoder_font(model)
    alphabet = "".join(owned)
    pairs = [(alphabet[i : i + 8], alphabet[i : i + 7][::-1] + alphabet[i + 7]) for i in range(88)]
    pairs += [("read file", "dear file"), ("copy a b", "copy b a")]
    pairs += [("x", "x" * 35), ("", "a")]
    differences = []
    for left, right in pairs:
        source, expected = [], []
        for prompt in (left, right):
            source.extend(("llmStart", *(owned[c] for c in prompt), "llmEnd"))
            expected.extend(("llmStart", *(owned[c] for c in prompt)))
            expected.extend(
                row[int(v) + 1] for row, v in zip(trits, model.encode(prompt), strict=True)
            )
            expected.append("llmEnd")
        assert font.shape(source) == expected
        differences.append(not np.array_equal(model.encode(left), model.encode(right)))
    assert all(differences[88:90])
    assert sum(differences[:88]) > 0
    assert model.max_sum == 56


def test_v2_mask_and_validation() -> None:
    model = positional_model()
    scores = np.full_like(model.scores, -2)
    q = np.arange(ASCII_COUNT)
    scores[q, 3 * CONTEXT_SIZE + 7 * ASCII_COUNT + q] = -1
    masked = replace(model, scores=scores)
    for first in ("a", "b", " "):
        chunk = masked.step(first + "?", [0] * CONTEXT_SIZE)
        assert (chunk.weights[:-1] == 0).all()
        assert (chunk.denominators == 1).all()
        np.testing.assert_array_equal(chunk.trits, masked.step("z?", [0] * CONTEXT_SIZE).trits)
    _, owned, trits, font = encoder_font(masked)
    prompt = "a?"
    assert font.shape(["llmStart", *(owned[c] for c in prompt), "llmEnd"]) == [
        "llmStart",
        *(owned[c] for c in prompt),
        *(row[int(v) + 1] for row, v in zip(trits, masked.encode(prompt), strict=True)),
        "llmEnd",
    ]
    scores[q, 3 * CONTEXT_SIZE + 7 * ASCII_COUNT + q] = -2
    with pytest.raises(ValueError, match="self attention"):
        replace(model, scores=scores)


def test_v2_decoder_all_states_and_stress() -> None:
    model = replace(random_model(42), version=2)
    program, font, pre_sign = compile_model(model)
    records = [(tokenizer.state_trits(i), "") for i in range(729)]
    for start in range(0, 729, 13):
        check_records(program, font, model, records[start : start + 13])
    mixed = [(tokenizer.state_trits(i), ("a0 ?z;~" * 3)[: i % 16]) for i in range(729)]
    for start in range(0, 729, 13):
        check_records(program, font, model, mixed[start : start + 13])
    # The step program and full autoregressive generator both cover all states.
    from tests.llm.test_gsub_decoder import check_generation, check_sums, generator_font

    check_sums(program, pre_sign, model, records[:13])
    check_sums(program, pre_sign, model, mixed[:16])
    generator, full_font = generator_font(model)
    contexts = [context for context, _ in records]
    for start in range(0, 729, 13):
        check_generation(generator, full_font, model, contexts[start : start + 13])
    check_generation(generator, full_font, model, [contexts[364]] * 13)


def test_v2_load(tmp_path: Path) -> None:
    encoder = positional_model()
    decoder = replace(random_model(2), version=2)
    np.savez(
        tmp_path / "encoder.npz",
        version=2,
        scores=encoder.scores,
        values=encoder.values,
        projection=encoder.projection,
        residual=encoder.residual,
    )
    np.savez(
        tmp_path / "decoder.npz",
        version=2,
        queries=decoder.queries,
        keys=decoder.keys,
        values=decoder.values,
        readout=decoder.readout,
    )
    assert CompactEncoder.load(tmp_path).version == 2
    assert type(decoder).load(tmp_path).version == 2


def test_v2_full_command_stress() -> None:
    encoder = positional_model()
    decoder = replace(random_model(42), version=2)
    decoder = replace(decoder, readout=np.full_like(decoder.readout, tokenizer.encode("Z", 1)[0]))
    assembler = Assembler()
    owned = input_glyphs(assembler, ("llmStart", "llmEnd"))
    trits = install_encoder(assembler, owned, encoder, consume=True)
    generator = install_generator(assembler, decoder, trits=trits)
    font = GSUBFont(assembler)
    wrapper = [owned[c] for c in "llm"]
    record = [*wrapper, "llmStart", owned["a"], "llmEnd"]
    output = [
        *wrapper,
        "llmStart",
        *([generator.output[tokenizer.encode("Z", 1)[0]]] * 16),
        "llmEnd",
    ]
    source = [owned["$"], *record * 13, owned["x"]]
    assert len(source) == 80
    assert font.shape(source) == [owned["$"], *output * 13, owned["x"]]


def test_standalone_capacity() -> None:
    from src import ROOT

    v1 = CompactEncoder.load(ROOT / "assets/llm")
    v2 = positional_model()
    decoder = random_model(42)
    capacities = []
    for encoder, dec in ((v1, decoder), (v2, replace(decoder, version=2))):
        assembler = Assembler()
        owned = input_glyphs(assembler, ("llmStart", "llmEnd"))
        trits = install_encoder(assembler, owned, encoder, consume=True)
        install_generator(assembler, dec, trits=trits, prune=False)
        font = GSUBFont(assembler)
        capacities.append(inspect(BytesIO(font.font.face.blob.data)))
    before, after = capacities
    print("capacity v1:", before)
    print("capacity v2:", after)
    assert after.glyphs <= before.glyphs
    assert after.lookup_head_bytes <= before.lookup_head_bytes
    assert after.referenced_subtables <= before.referenced_subtables
    assert after.max_extension_offset <= before.max_extension_offset
