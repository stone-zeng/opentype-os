"""Play the radar by shaping the same command at different cursor positions."""

import pytest
import uharfbuzz as hb

from tests.support.terminal import screen, shape


def at(machine, x, y, **replay):
    tt, color_tt, mono, color = machine
    fonts = hb.Font(mono.face), hb.Font(color.face)
    for font in fonts:
        font.set_variations({"CURX": x, "CURY": y, **replay})
    return tt, color_tt, *fonts


def radar(machine, text="$game;", features=None):
    return [item for item in shape(machine, text, features) if item[0].startswith("radar.")]


@pytest.mark.parametrize("x,y", [(0, 0), (255, 255), (128, 128), (190, 94), (30.5, 210.5)])
def test_cursor_translation(machine, x, y):
    # Only the outline moves. The layout origin and total width stay fixed.
    instance = at(machine, x, y)
    result = shape(instance, "$game;")
    assert sum(item[3] for item in result) == 42800
    assert ("radar.cursor", 30000, -6100, 0, 0) in result
    gid = machine[0].getGlyphID("radar.cursor")
    for font in instance[2:]:
        box = font.get_glyph_extents(gid)
        assert box.x_bearing + box.width / 2 == 1800 + 36 * x
        assert box.y_bearing + box.height / 2 == 5450 - 36 * y
        assert box.width == -box.height > 0


@pytest.mark.parametrize(
    "x,y,level",
    [
        (0, 0, 0),
        (128, 128, 1),
        (140, 94, 2),
        (190, 122, 3),
        (178, 82, 4),
        (195, 94, 4),
        (190, 89, 4),
        (186, 90, 5),
        (194, 98, 5),
        (190, 94, 5),
    ],
)
@pytest.mark.parametrize("features", [None, {"calt": False}])
def test_signal_bands(machine, x, y, level, features):
    result = radar(at(machine, x, y), features=features)
    positions = {name: (px, py) for name, px, py, *_ in result}
    left, baseline = positions["radar.panel"]
    assert positions["radar.signal"] == (left + 1280 * level, baseline)
    # The underline switches from SIGNAL to LOCK only inside the innermost band.
    assert positions["radar.status"] == (left + (9590 if level == 5 else 0), baseline)
    assert sum(item[3] for item in result) == 12800


def test_game_with_replay_and_debugger(machine):
    locked = at(machine, 190, 94)
    assert radar(machine) == radar(at(machine, 128, 128))
    assert radar(at(machine, 190, 94, HIST=1, STEP=0), "$game;cls;") == radar(locked)
    assert not radar(at(machine, 190, 94, HIST=0))
    assert not radar(locked, features={"ss03": True})
    assert shape(locked, "$qr Hi;") == shape(machine, "$qr Hi;")


def test_radar_layers(fonts):
    mono, color = fonts
    layers = color["COLR"].ColorLayers
    for name in ("radar.panel", "radar.cursor", "radar.signal", "radar.status"):
        assert mono["glyf"][name].numberOfContours > 0
        (layer,) = layers[name]
        assert layer.name == name
    assert layers["radar.panel"][0].colorID != layers["radar.cursor"][0].colorID


def test_game_display_switches(machine):
    assert screen(machine, "$game;")[0] == ["$ game", "> OK", "$"]
    assert screen(machine, "$game extra;")[0] == ["$ game extra", "> ERR", "$"]
    for text in ("$game", "$game extra;", "game;", "$game;cls;", "$game;bye;", "$game;vga;"):
        assert not radar(machine, text)
    expected = radar(machine)
    for text in ("$game;game;", "$qr Hi;game;", "$vga;game;", "$game;echo hi;"):
        assert radar(machine, text) == expected
    result = shape(machine, "$game;qr Hi;")
    assert any(item[0] == "qr.fixed" for item in result)
    assert not any(item[0].startswith("radar.") for item in result)
