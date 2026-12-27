"""Exercise the integrated shell, compact model and terminal display."""

from collections.abc import Callable, Sequence

import numpy as np
import pytest
from fontTools.ttLib import TTFont

from src import ROOT
from src.font.color import Color
from src.llm.compact import CompactDecoder, CompactEncoder
from src.llm.v3 import BigramEncoder, BilinearSubwordDecoder
from tests.support.fonts import Machine, color_layers, instance, shape_buffer
from tests.support.terminal import INK, LEADING, PITCH, screen, shape


@pytest.fixture(scope="module")
def answer() -> Callable[[str], str]:
    assets = ROOT / "assets/llm"
    with np.load(assets / "encoder.npz", allow_pickle=False) as data:
        version = int(data["version"].item())
    if version == 3:
        v3_encoder = BigramEncoder.load(assets)
        v3_decoder = BilinearSubwordDecoder.load(assets)
        return lambda text: v3_decoder.generate(v3_encoder.encode(text))
    encoder = CompactEncoder.load(assets)
    decoder = CompactDecoder.load(assets)
    return lambda text: decoder.generate(encoder.encode(text))


def reply_ink(
    run: Sequence[tuple[str, int, int, int, int]],
) -> list[tuple[str, int, int, int, int]]:
    return [item for item in run if item[0].startswith(INK + "dout") and item[0].endswith(".text")]


@pytest.mark.parametrize("prompt", ["hi", "Hello, World!", "Q", "Q ", "x" * 35])
def test_reply_placement_advance(machine: Machine, answer: Callable[[str], str], prompt: str):
    expected = answer(prompt)
    program = f"$echo yo;llm {prompt};calc 3 + 4;"
    run = shape(machine, program)
    assert reply_ink(run) == [
        (f"{INK}dout{ord(c)}.text", (i + 2) * PITCH, -3 * LEADING, 0, 0)
        for i, c in enumerate(expected)
    ]
    assert (INK + "greater", 0, -3 * LEADING, 0, 0) in run
    assert sum(dx for _, _, _, dx, _ in run) == 48 * PITCH
    compact = shape(machine, program, {"calt": False})
    reply = [(g, dx) for g, _, _, dx, _ in compact if g.endswith(".text") and g.startswith("dout")]
    assert reply == [(f"dout{ord(c)}.text", PITCH) for c in expected]
    assert sum(dx for g, _, _, dx, _ in compact if g == "tty.pad") == (16 - len(expected)) * PITCH
    advancing = [g for g, _, _, dx, _ in compact if dx]
    assert advancing[-1] == "dout55.number"
    assert "dout121" in advancing and "dout111" in advancing


def test_prompt_boundaries_and_isolation(machine: Machine, answer: Callable[[str], str]):
    run = shape(machine, "$  llm  Q;")
    assert [g for g, *_ in reply_ink(run)] == [f"{INK}dout{ord(c)}.text" for c in answer("Q")]
    for role, text in [("command_", "llm"), ("text_", " Q")]:
        prefix = INK + role
        assert [g for g, *_ in run if g.startswith(prefix)] == [prefix + str(ord(c)) for c in text]
    for command in ("llm", "llm   ", "llmx foo", "llm " + "a" * 36):
        assert screen(machine, "$" + command + ";")[0][1:] == ["> ERR", "$"]
    assert screen(machine, "$llm hello")[0] == ["$ llm hello"]
    assert screen(machine, "$echo llm hello;")[0] == ["$ echo llm hello", "> llm hello", "$"]
    assert screen(machine, "llm hello;")[0] == []
    run = shape(machine, r"$write p \MH;run p;")
    assert [g for g, *_ in run if g.startswith(INK + "dout")] == [
        INK + "dout79.success",
        INK + "dout75.success",
    ]


def test_replay_suppression_requests(machine: Machine, answer: Callable[[str], str]):
    first, second = "a", "Q"
    program = f"$llm {first};llm {second};"
    first_glyphs = [f"{INK}dout{ord(c)}.text" for c in answer(first)]
    both = first_glyphs + [f"{INK}dout{ord(c)}.text" for c in answer(second)]
    assert [g for g, *_ in reply_ink(shape(machine, program))] == both
    assert [g for g, *_ in reply_ink(shape(instance(machine, HIST=1), program))] == first_glyphs
    stepped = f"$llm {first};write p +H;run p;llm {second};"
    assert [g for g, *_ in reply_ink(shape(instance(machine, STEP=0), stepped))] == first_glyphs
    assert not reply_ink(shape(machine, program, {"ss01": True}))
    assert not reply_ink(shape(machine, program + "bye;"))
    assert screen(machine, program + "cls;pwd;")[0] == ["$ pwd", "> /", "$"]
    assert [g for g, *_ in reply_ink(shape(machine, program + "exit;llm x;"))] == both


@pytest.mark.parametrize(
    ("prompt", "suffix", "length"), [("a", "x", 80), ("Q", "x", 80), ("~", "", 79)]
)
def test_many_requests_without_padding(
    machine: Machine, answer: Callable[[str], str], prompt: str, suffix: str, length: int
):
    full = "$" + f"llm {prompt};" * 13 + suffix
    assert len(full) == length
    lines = screen(machine, full)[0]
    assert [line for line in lines if line.startswith("> ")] == ["> " + answer(prompt)] * 7
    assert sum(dx for _, _, _, dx, _ in shape(machine, full)) == 48 * PITCH
    compact = shape(machine, full, {"calt": False})
    assert [g for g, *_ in compact if g.startswith("dout") and g.endswith(".text")] == [
        f"dout{ord(c)}.text" for _ in range(13) for c in answer(prompt)
    ]


def test_reply_colors(fonts: tuple[TTFont, TTFont]):
    mono, color = fonts
    layers = color_layers(color)
    glyphs = {
        name for name in mono.getGlyphOrder() if name.startswith("dout") and name.endswith(".text")
    }
    assert glyphs
    for name in glyphs:
        for glyph in (name, INK + name):
            assert [(layer.name, layer.colorID) for layer in layers[glyph]] == [(glyph, Color.TEXT)]
            original = glyph.removesuffix(".text")
            assert original not in layers
            assert mono["glyf"][glyph].compile(mono["glyf"]) == mono["glyf"][original].compile(
                mono["glyf"]
            )


def test_reply_clusters(machine: Machine, answer: Callable[[str], str]):
    mono, color, *fonts = machine
    program = "$llm a;llm Q;"
    for tt, font in zip((mono, color), fonts, strict=True):
        for features in (None, {"calt": False}):
            buf = shape_buffer(font, program, features)
            replies = [
                info
                for info in buf.glyph_infos
                if tt.getGlyphName(info.codepoint).endswith(".text")
                and "dout" in tt.getGlyphName(info.codepoint)
            ]
            assert len(replies) == len(answer("a")) + len(answer("Q"))
            assert {info.cluster for info in replies} == {len(program) - 1}
