"""Exercise the real shell, layout and decoder programs in built fonts."""

import pytest

from src import ROOT
from src.font.color import Color
from src.llm.compact import CompactEncoder
from src.llm.tokenizer import state_id
from tests.support.fonts import color_layers, instance
from tests.support.terminal import INK, LEADING, PITCH, screen, shape

ASSETS = ROOT / "assets/llm"


def replies(run):
    return [item for item in run if "llm" in item[0].lower()]


@pytest.fixture(scope="module")
def state():
    encoder = CompactEncoder.load(ASSETS)
    return lambda text: f"llm.state.{state_id(encoder.encode(text))}"


@pytest.mark.parametrize("prompt", ["hi", "Hello, World!", "glyph A  ", "x" * 35])
def test_reply_placement_and_compact_advance(machine, state, prompt):
    program = f"$echo yo;llm {prompt};add 3 4;"
    run = shape(machine, program)
    assert replies(run) == [(INK + state(prompt), 2 * PITCH, -3 * LEADING, 0, 0)]
    assert (INK + "greater", 0, -3 * LEADING, 0, 0) in run
    assert sum(dx for _, _, _, dx, _ in run) == 48 * PITCH
    compact = shape(machine, program, {"calt": False})
    assert [(g, dx) for g, _, _, dx, _ in replies(compact)] == [(state(prompt), 16 * PITCH)]
    assert [g for g, _, _, dx, _ in compact if dx][-7:] == [
        "divider",
        "dout121",
        "dout111",
        "separator",
        state(prompt),
        "separator",
        "dout55.number",
    ]


def test_prompt_boundaries_and_highlighting(machine, state):
    run = shape(machine, "$  llm   hello;")
    assert replies(run)[0][0] == INK + state("hello")
    for role, text in [("command_", "llm"), ("text_", "  hello")]:
        prefix = INK + role
        assert [g for g, *_ in run if g.startswith(prefix)] == [prefix + str(ord(c)) for c in text]
    for command in ("llm", "llm   ", "llmx foo", "llm " + "a" * 36):
        assert screen(machine, "$" + command + ";")[0][1:] == ["> ERR", "$"]
    assert screen(machine, "$llm hello")[0] == ["$ llm hello"]
    for program in ("llm hello;", "$echo llm hello;", r"$write p \MH;run p;"):
        assert not replies(shape(machine, program))


def test_terminal_replay_and_suppression(machine, state):
    program = "$llm copy a b;llm copy b a;"
    pair = [INK + state(s) for s in ("copy a b", "copy b a")]
    assert pair[0] != pair[1]
    assert [g for g, *_ in replies(shape(machine, program))] == pair
    assert [g for g, *_ in replies(shape(instance(machine, HIST=1), program))] == pair[:1]
    stepped = "$llm copy a b;write p +H;run p;llm copy b a;"
    assert [g for g, *_ in replies(shape(instance(machine, STEP=0), stepped))] == pair[:1]
    assert not replies(shape(machine, program, {"ss01": True}))
    assert not replies(shape(machine, program + "bye;"))
    assert screen(machine, program + "cls;pwd;")[0] == ["$ pwd", "> /", "$"]
    assert [g for g, *_ in replies(shape(machine, program + "exit;llm x;"))] == pair
    full = "$" + "llm a;" * 13 + "x"
    assert len(full) == 80
    assert [y for _, _, y, *_ in replies(shape(machine, full))] == [
        -row * LEADING for row in range(1, 15, 2)
    ]


def test_programs_and_color_layers(fonts):
    mono, color = fonts
    assert mono.getTableData("fpgm") == color.getTableData("fpgm")
    assert mono["maxp"].maxStorage <= 60_000
    layers = color_layers(color)
    for i in range(729):
        name = f"llm.state.{i}"
        code = mono["glyf"][name].program.getBytecode()
        for glyph, advance in ((name, 9600), (INK + name, 0)):
            for font in fonts:
                assert font["glyf"][glyph].program.getBytecode() == code
                assert font["hmtx"][glyph] == (advance, 0)
            assert [(x.name, x.colorID) for x in layers[glyph]] == [(glyph, Color.TEXT)]
