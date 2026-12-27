"""HarfBuzz equivalence tests for the version-three language model GSUB."""

from dataclasses import replace
from io import BytesIO
from pathlib import Path

import numpy as np
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

from src.font.ot import Assembler
from src.font.packing import inspect
from src.llm.gsub.decoder_v3 import V3GeneratorProgram, install_v3_generator
from src.llm.gsub.encoder_v3 import install_bigram_encoder
from src.llm.v3 import MAX_OUTPUT, BigramEncoder, BilinearSubwordDecoder
from tests.support.fonts import GSUBFont


def _owned(assembler: Assembler) -> dict[str, str]:
    owned = {chr(code): f"ascii.{code}" for code in range(32, 127)}
    for glyph in (*owned.values(), "llmStart", "llmEnd"):
        assembler.glyph(glyph, internal=False)
    return owned


def _encoder(seed: int = 7, channels: int = 8, clusters: int = 80) -> BigramEncoder:
    rng = np.random.default_rng(seed)
    bg_table = rng.integers(0, clusters, (49, 49), dtype=np.uint16)
    weights = rng.integers(-3, 4, (clusters, channels), dtype=np.int8)
    weights[0, :] = 0
    return BigramEncoder(bg_table, weights, rng.integers(-8, 9, channels, dtype=np.int8))


def _decoder(seed: int = 11, heads: int = 8, channels: int = 8) -> BilinearSubwordDecoder:
    rng = np.random.default_rng(seed + heads)
    vocab = ("a", "bc", "!", "xy", "Q", "0", "de", "?")
    rows = len(vocab) + 1
    key_dim = 4
    queries = rng.choice(np.array([-1, 1], dtype=np.int8), (8, rows, heads, key_dim))
    ctx_weights = rng.integers(-2, 3, (channels, heads, key_dim), dtype=np.int8)
    hist_weights = rng.integers(-1, 2, (rows, heads, key_dim), dtype=np.int8)
    head_bias = rng.integers(-4, 5, heads, dtype=np.int8)
    readout = rng.integers(0, rows, (rows, 1 << heads), dtype=np.uint16)
    return BilinearSubwordDecoder(
        vocab, queries, ctx_weights, hist_weights, head_bias, readout, "0" * 64
    )


def _encoder_font(
    model: BigramEncoder, *, consume: bool
) -> tuple[GSUBFont, dict[str, str], tuple[tuple[str, str], ...]]:
    assembler = Assembler()
    owned = _owned(assembler)
    bits = install_bigram_encoder(assembler, owned, model, consume=consume)
    return GSUBFont(assembler), owned, bits


def _decoder_font(
    model: BilinearSubwordDecoder, *, channels: int = 8
) -> tuple[GSUBFont, V3GeneratorProgram, tuple[tuple[str, str], ...]]:
    assembler = Assembler()
    bits = tuple(
        (assembler.glyph(f"input.{i}.0"), assembler.glyph(f"input.{i}.1")) for i in range(channels)
    )
    program = install_v3_generator(assembler, model, bits=bits)
    return GSUBFont(assembler), program, bits


def test_bigram_encoder_matches_numpy_and_preserves_records() -> None:
    model = _encoder()
    for consume in (False, True):
        font, owned, bits = _encoder_font(model, consume=consume)
        for length in range(1, 36):
            prompt = ("Read's file +?" * 3)[:length]
            source = ["llmStart", *(owned[character] for character in prompt), "llmEnd"]
            actual = font.shape(source)
            state = tuple(
                bits[channel][int(value)] for channel, value in enumerate(model.encode(prompt))
            )
            if consume:
                expected = ["llmStart", *state, "llmEnd"]
            else:
                expected = [
                    "llmStart",
                    *(owned[character] for character in prompt),
                    *state,
                    "llmEnd",
                ]
            assert actual == expected
        for prompt in ("", "x" * 36):
            source = ["llmStart", *(owned[character] for character in prompt), "llmEnd"]
            assert font.shape(source) == source
        assert model.encode("READ FILE").tolist() == model.encode("read file").tolist()
        assert not np.array_equal(model.encode("read file"), model.encode("dear file"))
        source = ["llmStart", owned["a"], "llmEnd", "llmStart", owned["b"], "llmEnd"]
        shaped = font.shape(source)
        assert shaped.count("llmEnd") == 2


def test_generator_matches_numpy_for_heads_and_records() -> None:
    for heads in (8, 9):
        model = _decoder(heads=heads)
        font, program, _ = _decoder_font(model)
        values = [np.zeros(model.channels, dtype=np.uint8), np.ones(model.channels, dtype=np.uint8)]
        source = [glyph for value in values for glyph in program.glyphs(value)]
        expected = [
            program.output[ord(character)]
            for value in values
            for character in model.generate(value)
        ]
        assert font.shape(source) == expected


def test_generator_expands_and_truncates_subwords() -> None:
    model = _decoder(heads=8)
    readout = np.ones_like(model.readout)
    model = replace(model, readout=readout, vocab=("ab", *model.vocab[1:]))
    font, program, _ = _decoder_font(model)
    expected = model.generate(np.zeros(model.channels, dtype=np.uint8))
    assert len(expected) == MAX_OUTPUT
    shaped = font.shape(program.glyphs(np.zeros(model.channels, dtype=np.uint8)))
    assert shaped == [program.output[ord(character)] for character in expected[:MAX_OUTPUT]]


def test_v3_standalone_capacity(tmp_path: Path) -> None:
    for heads in (8, 9):
        rng = np.random.default_rng(heads)
        vocab = tuple(chr(32 + index % 95) for index in range(160))
        model = BilinearSubwordDecoder(
            vocab,
            rng.choice(np.array([-1, 1], dtype=np.int8), (16, 161, heads, 4)),
            rng.integers(-3, 4, (20, heads, 4), dtype=np.int8),
            rng.integers(-1, 2, (161, heads, 4), dtype=np.int8),
            rng.integers(-16, 17, heads, dtype=np.int8),
            rng.integers(0, 161, (161, 1 << heads), dtype=np.uint16),
            "0" * 64,
        )
        assembler = Assembler()
        owned = _owned(assembler)
        encoder = _encoder(seed=heads, channels=20, clusters=850)
        bits = install_bigram_encoder(assembler, owned, encoder, consume=True)
        install_v3_generator(assembler, model, bits=bits)
        assert len(assembler.glyphs) - len(owned) - 3 <= 5_400
        builder = FontBuilder(1000, isTTF=True)
        names = list(assembler.glyphs)
        builder.setupGlyphOrder(names)
        builder.setupCharacterMap({0xF0000 + index: name for index, name in enumerate(names[1:])})
        builder.setupGlyf({name: TTGlyphPen(None).glyph() for name in names})
        builder.setupHorizontalMetrics(dict.fromkeys(names, (600, 0)))
        builder.setupHorizontalHeader(ascent=800, descent=-200)
        builder.setupNameTable({"familyName": "v3", "styleName": "Regular"})
        builder.setupOS2()
        builder.setupPost()
        builder.setupMaxp()
        assembler.install(builder.font)
        data = BytesIO()
        builder.font.save(data)
        font_path = tmp_path / f"v3-{heads}.ttf"
        font_path.write_bytes(data.getvalue())
        font = TTFont(font_path)
        assert len(font.getTableData("GSUB")) <= 1_200_000
        assert inspect(font_path).gsub_bytes <= 1_200_000


def test_long_multirecord_stress() -> None:
    encoder = _encoder(channels=20)
    decoder = _decoder(channels=20, heads=9)
    assembler = Assembler()
    owned = _owned(assembler)
    bits = install_bigram_encoder(assembler, owned, encoder, consume=True)
    program = install_v3_generator(assembler, decoder, bits=bits)
    font = GSUBFont(assembler)
    records = [f"read file {i} +?" * 5 for i in range(13)]
    source = [
        glyph
        for record in records
        for glyph in ("llmStart", *(owned[c] for c in record[:35]), "llmEnd")
    ]
    shaped = font.shape(source)
    expected = [
        glyph
        for record in records
        for glyph in (
            "llmStart",
            *(
                program.output[ord(character)]
                for character in decoder.generate(encoder.encode(record[:35]))
            ),
            "llmEnd",
        )
    ]
    assert shaped == expected
