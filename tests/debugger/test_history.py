"""Shape the same input at different HIST positions in both fonts."""

import pytest
import uharfbuzz as hb

from tests.support.terminal import shape


def replay(machine, text, position, features=None, step=65):
    # Share the immutable faces without changing the session's default fonts.
    tt, tt_color, mono, color = machine
    fonts = hb.Font(mono.face), hb.Font(color.face)
    for font in fonts:
        font.set_variations({"HIST": position, "STEP": step})
    return shape((tt, tt_color, *fonts), text, features)


def test_variation_axes(fonts):
    expected = [
        ("HIST", 33, 33),
        ("STEP", 65, 65),
        ("CURX", 128, 255),
        ("CURY", 128, 255),
        ("TIME", 0, 1000),
    ]
    for font in fonts:
        axes = font["fvar"].axes
        records = font["STAT"].table.DesignAxisRecord.Axis
        for axis, record, (tag, default, limit) in zip(axes, records, expected, strict=True):
            assert axis.axisTag == record.AxisTag == tag
            assert (axis.minValue, axis.defaultValue, axis.maxValue) == (0, default, limit)
            assert font["name"].getDebugName(axis.axisNameID)
            assert font["name"].getDebugName(record.AxisNameID)


@pytest.mark.parametrize(
    "text",
    [
        "$new A;row 1 ...##...;row 2 ..#..#..;set 4 5;flip x;save;show A;",
        "$axis SIZE 0 100 50;new A;master 2;set 3 4;save;show A;axis SIZE 100;show A;",
        "$new A;pal 224 252 28;row 1 123.....;pal 0 3 255;save;type A;show A;",
    ],
)
def test_history_restores_draft_previews(machine, text):
    # Later input suppresses automatic previews unless cut before the CPU sees it.
    ends = [1] + [i + 1 for i, char in enumerate(text) if char == ";"]
    for position, end in enumerate(ends):
        assert replay(machine, text, position) == shape(machine, text[:end]), position


@pytest.mark.parametrize("view", ["ss01", "ss02", "ss03", "ss04", "ss05"])
def test_history_restores_debugger_before_next_command(machine, view):
    prefix = "$write p ++?H;run p;"
    features = {view: True}
    assert replay(machine, prefix + "ls;", 2, features) == shape(machine, prefix, features)


@pytest.mark.parametrize("view", [None, "ss01", "ss02", "ss03", "ss04", "ss05"])
def test_shutdown_cannot_be_rewound(machine, view):
    text = "$write p ++?H;run p;  bye  ;echo ignored;"
    expected = shape(machine, text)
    assert any(name == "powerOff" for name, *_ in expected)
    for hist, step in [(0, 0), (1, 65), (2, 1), (33, 0), (33, 65)]:
        assert replay(machine, text, hist, {view: True} if view else None, step) == expected


@pytest.mark.parametrize(
    ("text", "position", "expected"),
    [
        ("plain $echo hi;bye;", 0, "plain $echo hi;bye;"),
        ("  $echo hi;", 0, "  $"),
        ("$echo $~;echo more;", 1, "$echo $~;"),
        ("$qr Hi;cls;", 1, "$qr Hi;"),
        ("$write p ,+.;bf p A;echo more;", 2, "$write p ,+.;bf p A;"),
        ("$echo one;echo two;", 1.49, "$echo one;"),
        ("$echo one;echo two;", 1.5, "$echo one;echo two;"),
        ("$;bad;echo more;", 2, "$;bad;"),
        ("$echo hi;incomplete", 1, "$echo hi;"),
        ("$echo hi;incomplete", 2, "$echo hi;incomplete"),
        ("$echo hi;bye;ls;", 1, "$echo hi;bye;ls;"),
        ("$bye;ls;", 0, "$bye;ls;"),
        ("$echo hi;echo bye;byes;bye now;b y e;bye", 1, "$echo hi;"),
        ("$echo before;exit;bye;", 0, "$echo before;exit;bye;"),
        ("$" + ";" * 32 + "ls;", 32, "$" + ";" * 32),
        ("$" + ";" * 32 + "ls;", 32.5, "$" + ";" * 32 + "ls;"),
        ("$" + ";" * 33 + "ls;", 33, "$" + ";" * 33 + "ls;"),
    ],
)
def test_history_input_boundaries(machine, text, position, expected):
    features = {"calt": False}
    assert replay(machine, text, position, features) == shape(machine, expected, features)
