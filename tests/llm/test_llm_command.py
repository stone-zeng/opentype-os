"""Exercise the integrated shell, language model, and terminal display."""

from collections.abc import Callable, Sequence

import pytest
from fontTools.ttLib import TTFont

from src import ROOT
from src.llm.model import BigramEncoder, BilinearSubwordDecoder
from tests.support.fonts import Machine, color_layers, instance, shape_buffer
from tests.support.terminal import INK, LEADING, PITCH, screen, shape


@pytest.fixture(scope="module")
def answer() -> Callable[[str], str]:
    assets = ROOT / "assets/llm"
    encoder = BigramEncoder.load(assets)
    decoder = BilinearSubwordDecoder.load(assets)
    return lambda text: decoder.generate(encoder.encode(text))


def plain_dout_ink(
    run: Sequence[tuple[str, int, int, int, int]], *, row: int | None = None
) -> list[tuple[str, int, int, int, int]]:
    return [
        item
        for item in run
        if item[0].startswith(INK + "dout")
        and "." not in item[0][len(INK) :]
        and (row is None or item[2] == row * LEADING)
    ]


@pytest.mark.parametrize("prompt", ["hi", "Hello, World!", "Q", "Q ", "x" * 35])
def test_reply_placement_advance(machine: Machine, answer: Callable[[str], str], prompt: str):
    expected = answer(prompt)
    program = f"$echo yo;llm {prompt};calc 3 + 4;"
    run = shape(machine, program)
    row = -(3 + (len(f"$ llm {prompt}") > 32))
    assert plain_dout_ink(run, row=row) == [
        (f"{INK}dout{ord(c)}", (i + 2) * PITCH, row * LEADING, 0, 0) for i, c in enumerate(expected)
    ]
    assert (INK + "greater", 0, row * LEADING, 0, 0) in run
    assert sum(dx for _, _, _, dx, _ in run) == 32 * PITCH
    compact = shape(machine, program, {"calt": False})
    advancing = [(g, dx) for g, _, _, dx, _ in compact if dx]
    seps = [i for i, (g, _) in enumerate(advancing) if g == "separator"]
    assert len(seps) == 2
    reply = [item for item in advancing[seps[0] + 1 : seps[1]] if item[0].startswith("dout")]
    assert reply == [(f"dout{ord(c)}", PITCH) for c in expected]
    assert sum(dx for g, _, _, dx, _ in compact if g == "tty.pad") == (16 - len(expected)) * PITCH
    names = [g for g, _ in advancing]
    assert names[-1] == "dout55.number"
    assert "dout121" in names and "dout111" in names


def test_prompt_boundaries_and_isolation(machine: Machine, answer: Callable[[str], str]):
    run = shape(machine, "$  llm  Q;")
    assert [g for g, *_ in plain_dout_ink(run)] == [f"{INK}dout{ord(c)}" for c in answer("Q")]
    for role, text in [("command_", "llm"), ("text_", " Q")]:
        prefix = INK + role
        assert [g for g, *_ in run if g.startswith(prefix)] == [prefix + str(ord(c)) for c in text]
    for command in ("llm", "llm   ", "llmx foo", "llm " + "a" * 36):
        assert screen(machine, "$" + command + ";")[0][-2:] == ["> ERR", "$"]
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
    first_glyphs = [f"{INK}dout{ord(c)}" for c in answer(first)]
    both = first_glyphs + [f"{INK}dout{ord(c)}" for c in answer(second)]
    assert [g for g, *_ in plain_dout_ink(shape(machine, program))] == both
    assert [g for g, *_ in plain_dout_ink(shape(instance(machine, HIST=1), program))] == (
        first_glyphs
    )
    stepped = f"$llm {first};write p +H;run p;llm {second};"
    assert [g for g, *_ in plain_dout_ink(shape(instance(machine, STEP=0), stepped))] == (
        first_glyphs
    )
    assert not plain_dout_ink(shape(machine, program, {"ss01": True}))
    assert not plain_dout_ink(shape(machine, program + "bye;"))
    assert screen(machine, program + "cls;pwd;")[0] == ["$ pwd", "> /", "$"]
    assert [g for g, *_ in plain_dout_ink(shape(machine, program + "exit;llm x;"))] == both


@pytest.mark.parametrize(
    ("prompt", "suffix", "length"), [("a", "x", 80), ("Q", "x", 80), ("~", "", 79)]
)
def test_many_requests_without_padding(
    machine: Machine, answer: Callable[[str], str], prompt: str, suffix: str, length: int
):
    full = "$" + f"llm {prompt};" * 13 + suffix
    assert len(full) == length
    lines = screen(machine, full)[0]
    assert [line for line in lines if line.startswith("> ")] == ["> " + answer(prompt)] * 12
    assert sum(dx for _, _, _, dx, _ in shape(machine, full)) == 32 * PITCH
    compact = shape(machine, full, {"calt": False})
    assert [g for g, *_ in compact if g.startswith("dout") and "." not in g] == [
        f"dout{ord(c)}" for _ in range(13) for c in answer(prompt)
    ]


def test_reply_uses_plain_foreground_like_echo(
    machine: Machine, fonts: tuple[TTFont, TTFont], answer: Callable[[str], str]
):
    mono, color = fonts
    layers = color_layers(color)
    assert not any(
        name.startswith("dout") and name.endswith(".text") for name in mono.getGlyphOrder()
    )
    reply = answer("Q")
    run = shape(machine, "$llm Q;")
    glyphs = [g for g, *_ in plain_dout_ink(run)]
    assert glyphs == [f"{INK}dout{ord(c)}" for c in reply]
    for g in glyphs:
        assert g not in layers
        assert g.removeprefix(INK) not in layers


def test_reply_clusters(machine: Machine, answer: Callable[[str], str]):
    mono, color, *fonts = machine
    program = "$llm a;llm Q;"
    for tt, font in zip((mono, color), fonts, strict=True):
        for features in (None, {"calt": False}):
            buf = shape_buffer(font, program, features)
            replies = [
                info
                for info in buf.glyph_infos
                if "dout" in tt.getGlyphName(info.codepoint)
                and "." not in tt.getGlyphName(info.codepoint).removeprefix(INK)
            ]
            assert len(replies) == len(answer("a")) + len(answer("Q"))
            assert {info.cluster for info in replies} == {len(program) - 1}
