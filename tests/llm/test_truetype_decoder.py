"""Run the Transformer glyph programs with the native FreeType interpreter."""

from contextlib import contextmanager
from dataclasses import replace
from io import BytesIO
from random import Random

import numpy as np
import pytest
import uharfbuzz as hb
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont

from src import ROOT
from src.font import outlines
from src.font.ot import Assembler
from src.font.truetype.assembler import FontProgram
from src.llm import tokenizer
from src.llm.compact import BOS_INDEX, CompactDecoder, CompactEncoder
from src.llm.gsub.encoder import install_encoder, install_state_programs
from src.llm.truetype.decoder import emit_decoder
from src.llm.truetype.raster import OFFLINE, build_atlas, install_decoder
from tests.support.fonts import GSUBFont, shape_buffer

ASSETS = ROOT / "assets/llm"
START, END = "\ue000", "\ue001"


@pytest.fixture(scope="module")
def model():
    return CompactDecoder.load(ASSETS)


@pytest.fixture(scope="module")
def atlas():
    result = build_atlas()
    assert result.shape == (95, 12, 6)
    assert not result[0].any()
    assert len(np.unique(result, axis=0)) == 95
    return result


def serialize(tt):
    data = BytesIO()
    tt.save(data)
    return data.getvalue()


def empty_states():
    a = Assembler()
    names = [a.glyph(f"state.{i}") for i in range(729)]
    a.glyph("llmCanvas")
    return TTFont(BytesIO(GSUBFont(a).font.face.blob.data)), names


@pytest.fixture(scope="module")
def ft():
    return pytest.importorskip("freetype", reason="optional native interpreter check")


def test_native_attention_sums_tokens_and_stop_step_for_every_state(model, ft):
    class TraceProgram(FontProgram):
        @contextmanager
        def function(self, name, **kwargs):
            with super().function(name, **kwargs) as f:
                yield f
                if name.startswith("head_"):
                    # Expose the signed sum as a Y coordinate before quantization.
                    f.op("DUP").load(count).op("SWAP", "SCFS")
                    f.load(count).push(1).op("ADD").store(count)

    program = TraceProgram()
    count = program.reserve("count")
    emit_decoder(program, model)
    with program.function("trace", inputs=6) as trace:
        trace.op("SVTCA").push(0).store(count).call("generate")
        slots = [count, *program.storage["history"], *program.storage["row"]]
        for point, slot in enumerate(slots, start=16 * 8):
            trace.push(point).load(slot).op("SCFS")
    tt, names = empty_states()
    program.install(tt)
    pen = TTGlyphPen(None)
    for x in range(0, 16 * 8 + len(slots), 4):
        outlines.rectangle(pen, x, 0, x + 2, 400)
    tt["glyf"]["llmCanvas"] = pen.glyph()
    install_state_programs(tt, names, "llmCanvas", decoder_function=trace.index)
    face = ft.Face.from_bytes(serialize(tt))
    face.set_pixel_sizes(0, 10)
    for i, name in enumerate(names):
        face.load_glyph(tt.getGlyphID(name), ft.FT_LOAD_PEDANTIC | ft.FT_LOAD_NO_AUTOHINT)
        ys = [y for x, y in face.glyph.outline.points]
        trits = tokenizer.state_trits(i)
        text = ""
        sums = []
        for _ in range(16):
            step = model.step(trits, text)
            sums.extend(step.sums)
            if step.token == tokenizer.EOS:
                break
            text += tokenizer.decode([step.token])
        assert ys[: len(sums)] == sums
        history = [3 * j + value + 1 for j, value in enumerate(trits)] + [BOS_INDEX]
        history.extend(BOS_INDEX + ord(c) - 31 for c in text.ljust(16))
        assert ys[128 : 128 + len(slots)] == [len(sums), *history, step.token - tokenizer.EOS]


@pytest.fixture(scope="module")
def compiled(model):
    encoder = CompactEncoder.load(ASSETS)
    a = Assembler()
    owned = {chr(i): a.glyph(f"ascii.{i}", width=600, internal=False) for i in range(32, 127)}
    cmap = {
        START: a.glyph("llmStart", internal=False),
        END: a.glyph("llmEnd", internal=False),
        **owned,
    }
    states = install_encoder(a, owned, encoder)
    a.glyph("llmCanvas")
    tt = TTFont(BytesIO(GSUBFont(a, cmap).font.face.blob.data))
    program = install_decoder(tt, states, model)
    assert program.functions["decode"].operations + 2 < 1_000_000
    mono = serialize(tt)
    with TTFont(BytesIO(mono)) as saved:
        limits = saved["maxp"]
        assert limits.maxStorage == program.size <= 60_000
        assert limits.maxStackElements == program.functions["decode"].peak
        assert limits.maxFunctionDefs == len(program.functions)
        assert limits.maxSizeOfInstructions == 9
        assert limits.maxCompositePoints == 4608
        assert limits.maxCompositeContours == 1152
    builder = FontBuilder(font=tt)
    builder.setupCPAL([[(0.2, 0.6, 0.4, 1.0)]])
    builder.setupCOLR({name: [(name, 0)] for name in states}, version=0)
    return encoder, [tt.getGlyphID(g) for g in states], mono, serialize(tt)


def expected(atlas, text):
    cells = atlas[[ord(c) - 32 for c in text.ljust(16)]]
    return cells.transpose(1, 0, 2).reshape(12, 96)


def test_font_program_and_atlas(compiled, atlas):
    _, gids, mono, color = compiled
    assert len(set(gids)) == 729
    with TTFont(BytesIO(mono)) as a, TTFont(BytesIO(color)) as b:
        assert a.getTableData("fpgm") == b.getTableData("fpgm")
        assert len(a["glyf"]["llmCanvas"].coordinates) == 4 * atlas[0].size * 16


def render(ft, face, gid, scale=1, flags=0):
    face.set_pixel_sizes(0, 10 * scale)
    face.load_glyph(gid, ft.FT_LOAD_PEDANTIC | ft.FT_LOAD_NO_AUTOHINT | ft.FT_LOAD_RENDER | flags)
    glyph = face.glyph
    bitmap = glyph.bitmap
    pixels = np.frombuffer(bytes(bitmap.buffer), dtype=np.uint8).reshape(bitmap.rows, bitmap.pitch)
    if flags & ft.FT_LOAD_COLOR:
        assert bitmap.pixel_mode == ft.FT_PIXEL_MODE_BGRA
        pixels = pixels[:, 3::4]
    image = np.zeros((12 * scale, 96 * scale), dtype=np.uint8)
    x, y = glyph.bitmap_left, 9 * scale - glyph.bitmap_top
    image[y : y + bitmap.rows, x : x + bitmap.width] = pixels[:, : bitmap.width]
    return image


def test_random_order_and_repeated_rasterization_of_every_state(compiled, model, atlas, ft):
    _, gids, mono, _ = compiled
    face = ft.Face.from_bytes(mono)
    order = list(range(729))
    Random(3509).shuffle(order)
    for i in order + order[:10]:
        text = model.generate(tokenizer.state_trits(i))
        np.testing.assert_array_equal(render(ft, face, gids[i]), expected(atlas, text) * 255)


def test_harfbuzz_to_color_bitmap_and_unhinted_fallback(compiled, model, atlas, ft):
    encoder, gids, mono, color = compiled
    prompts = ["", "hello", "copy a b", "copy b a", "~" * 35]
    text = "".join(START + prompt + END for prompt in prompts)
    for data, flag in ((mono, 0), (color, ft.FT_LOAD_COLOR)):
        buf = shape_buffer(hb.Font(hb.Face(data)), text)
        face = ft.Face.from_bytes(data)
        offset = 0
        for i, prompt in enumerate(prompts):
            offset += len(prompt) + 2
            info = buf.glyph_infos[offset + i]
            trits = encoder.encode(prompt)
            assert info.cluster == offset - 1
            assert info.codepoint == gids[tokenizer.state_id(trits)]
            assert buf.glyph_positions[offset + i].x_advance == 9600
            for flags, answer in (
                (flag, model.generate(trits)),
                (flag | ft.FT_LOAD_NO_HINTING, OFFLINE),
            ):
                pixels = expected(atlas, answer).repeat(2, 0).repeat(2, 1)
                np.testing.assert_array_equal(
                    render(ft, face, info.codepoint, 2, flags), pixels * 255
                )


@pytest.mark.parametrize("char", ["", "[", "~"])
def test_immediate_eos_and_full_length_at_fractional_sizes(model, atlas, char, ft):
    tt, names = empty_states()
    token = tokenizer.encode(char, 1)[0] if char else tokenizer.EOS
    constant = replace(model, readout=np.full_like(model.readout, token))
    install_decoder(tt, names, constant)
    face = ft.Face.from_bytes(serialize(tt))
    gid = tt.getGlyphID(names[-1])
    assert constant.generate([1] * 6) == char * 16
    pixels = expected(atlas, char * 16)
    for size in (10.5, 16, 36.25, 42):
        face.set_char_size(0, int(64 * size), 72, 72)
        face.load_glyph(gid, ft.FT_LOAD_PEDANTIC | ft.FT_LOAD_NO_AUTOHINT)
        points = np.array(face.glyph.outline.points).reshape(16, 12, 6, 4, 2)
        ys = points[..., 1].transpose(1, 0, 2, 3).reshape(12, 96, 4)
        np.testing.assert_array_equal(ys[:, :, 0], ys[:, :, 3])
        np.testing.assert_array_equal(ys[:, :, 1], ys[:, :, 2])
        height = ys[:, :, 1] - ys[:, :, 0]
        np.testing.assert_array_equal(height > 0, pixels)
        np.testing.assert_allclose(height, pixels * (size * 6.4), atol=1)


def test_invalid_decoder_inputs_weights_and_state_slots(model, tmp_path):
    for trits, prefix in [([0] * 5, ""), ([2] * 6, ""), ([0] * 6, "x" * 16), ([0] * 6, "é")]:
        with pytest.raises(ValueError):
            model.step(trits, prefix)
    for name in ("queries", "keys", "values", "readout"):
        with pytest.raises(ValueError, match=name):
            replace(model, **{name: np.zeros_like(getattr(model, name))})
    (tmp_path / "decoder.npz").write_bytes((ASSETS / "decoder.npz").read_bytes())
    (tmp_path / "encoder.npz").write_bytes(b"other encoder")
    with pytest.raises(ValueError, match="do not match"):
        CompactDecoder.load(tmp_path)
    np.savez(tmp_path / "decoder.npz", version=0)
    with pytest.raises(ValueError, match="version"):
        CompactDecoder.load(tmp_path)
    tt, names = empty_states()
    with pytest.raises(ValueError, match="729"):
        install_decoder(tt, names[:-1], model)
    with pytest.raises(ValueError, match="canvas"):
        install_decoder(tt, names, model, template=".notdef")
    assert "fpgm" not in tt and tt["glyf"]["llmCanvas"].numberOfContours == 0
