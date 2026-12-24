"""Shape the same input at different HIST positions in both fonts."""

import pytest
import uharfbuzz as hb

from tests.support.terminal import shape


def replay(machine, text, position, features=None):
    # Share the immutable faces without changing the session's default fonts.
    tt, tt_color, mono, color = machine
    fonts = hb.Font(mono.face), hb.Font(color.face)
    for font in fonts:
        font.set_variations({"HIST": position})
    return shape((tt, tt_color, *fonts), text, features)


def test_history_axis(fonts):
    for font in fonts:
        (axis,) = font["fvar"].axes
        assert axis.axisTag == "HIST"
        assert (axis.minValue, axis.defaultValue, axis.maxValue) == (0, 33, 33)
        assert font["name"].getDebugName(axis.axisNameID)
        (record,) = font["STAT"].table.DesignAxisRecord.Axis
        assert record.AxisTag == "HIST"
        assert font["name"].getDebugName(record.AxisNameID)


def test_history_restores_draft_previews(machine):
    # Later input suppresses automatic previews unless cut before the CPU sees it.
    text = "~new A;row 1 ...##...;row 2 ..#..#..;set 4 5;flip x;save;show A;"
    ends = [1] + [i + 1 for i, char in enumerate(text) if char == ";"]
    for position, end in enumerate(ends):
        assert replay(machine, text, position) == shape(machine, text[:end]), position


@pytest.mark.parametrize("view", ["ss01", "ss02", "ss03", "ss04", "ss05"])
def test_history_restores_debugger_before_shutdown(machine, view):
    prefix = "~write p ++?H;run p;"
    features = {view: True}
    assert replay(machine, prefix + "bye;", 2, features) == shape(machine, prefix, features)


@pytest.mark.parametrize(
    ("text", "position", "expected"),
    [
        ("plain ~echo hi;bye;", 0, "plain ~echo hi;bye;"),
        ("  ~echo hi;", 0, "  ~"),
        ("~echo ~;echo more;", 1, "~echo ~;"),
        ("~echo one;echo two;", 1.49, "~echo one;"),
        ("~echo one;echo two;", 1.5, "~echo one;echo two;"),
        ("~;bad;echo more;", 2, "~;bad;"),
        ("~echo hi;incomplete", 1, "~echo hi;"),
        ("~echo hi;incomplete", 2, "~echo hi;incomplete"),
        ("~echo hi;bye;ls;", 2, "~echo hi;bye;"),
        ("~" + ";" * 32 + "ls;", 32, "~" + ";" * 32),
        ("~" + ";" * 32 + "ls;", 32.5, "~" + ";" * 32 + "ls;"),
        ("~" + ";" * 33 + "ls;", 33, "~" + ";" * 33 + "ls;"),
    ],
)
def test_history_input_boundaries(machine, text, position, expected):
    features = {"calt": False}
    assert replay(machine, text, position, features) == shape(machine, expected, features)
