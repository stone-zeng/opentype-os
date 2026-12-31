"""Play the radar by shaping the same command at different cursor positions."""

import pytest
from fontTools.pens.areaPen import AreaPen
from fontTools.pens.boundsPen import BoundsPen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.ttLib import TTFont

from src.display.games.radar import METER_COLORS, TARGETS
from tests.support.fonts import HBFont, Machine, at, color_layers
from tests.support.framebuffer import COLORS, PALETTE_START
from tests.support.terminal import screen, shape


def radar(
    machine: Machine, text: str = "$game radar;", features: dict[str, bool] | None = None
) -> list[tuple[str, int, int, int, int]]:
    return [item for item in shape(machine, text, features) if item[0].startswith("radar.")]


def signal_level(machine: Machine, seed: int, font: HBFont | None = None) -> int:
    index = seed * (10 * seed + 3) % 64
    gid = machine[0].getGlyphID(f"radar.signal{index}")
    pen = BoundsPen(None)
    (font or machine[2]).draw_glyph_with_pen(gid, pen)
    x0, _, x1, _ = pen.bounds
    assert x0 == 3700
    width = x1 - x0
    # HarfBuzz accumulates gvar deltas in floating-point font units.
    level = round(width / 1680)
    assert width == pytest.approx(level * 1680, abs=0.01)
    return level


def expected_level(x: float, y: float, tx: float, ty: float) -> int:
    distance = max(abs(x - tx), abs(y - ty))
    return next(
        (
            level
            for radius, level in ((4, 5), (12, 4), (28, 3), (50, 2), (80, 1))
            if distance <= radius
        ),
        0,
    )


@pytest.mark.parametrize("x,y", [(0, 0), (255, 255), (128, 128), (195, 94), (30.5, 210.5)])
def test_cursor_translation(machine: Machine, x: float, y: float):
    # Only the outline moves. The layout origin and total width stay fixed.
    instance = at(machine, x, y)
    result = shape(instance, "$game radar;")
    assert sum(item[3] for item in result) == 33200
    assert ("radar.cursor0", 20400, -6100, 0, 0) in result
    gid = machine[0].getGlyphID("radar.cursor0")
    for font in instance[2:]:
        box = font.get_glyph_extents(gid)
        assert box is not None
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
def test_signal_bands(
    machine: Machine, x: int, y: int, level: int, features: dict[str, bool] | None
):
    instance = at(machine, x, y)
    result = radar(instance, features=features)
    positions = {name: (px, py) for name, px, py, *_ in result}
    left, baseline = positions["radar.panel"]
    assert positions["radar.signal0"] == (left, baseline)
    assert signal_level(instance, 0) == level
    assert sum(item[3] for item in result) == 12800


def target(seed: int) -> tuple[int, int]:
    # Reference calculation for the shell's quadratic congruential step.
    return TARGETS[seed * (10 * seed + 3) % 64]


def ink_names(seed: int) -> list[str]:
    index = TARGETS.index(target(seed))
    return [f"radar.ink{index}_{layer}" for layer in range(3)]


def visible_contours(
    machine: Machine,
    font: HBFont,
    name: str,
    x: float,
    y: float,
    center: tuple[float, float] | None = None,
) -> tuple[bool, ...]:
    """Detect collapsed contours by measuring their area in the instantiated glyph."""
    font.set_variations({"CURX": x, "CURY": y})
    recording = RecordingPen()
    font.draw_glyph_with_pen(machine[0].getGlyphID(name), recording)
    pen = AreaPen(None)
    bounds = BoundsPen(None)
    areas = []
    for operation, arguments in recording.value:
        getattr(pen, operation)(*arguments)
        getattr(bounds, operation)(*arguments)
        if operation in ("closePath", "endPath"):
            visible = abs(pen.value) > 0.5
            if center is not None and bounds.bounds is not None:
                x0, y0, x1, y1 = bounds.bounds
                cx, cy = center
                visible &= cx - 700 <= x0 <= x1 <= cx + 700 and cy - 700 <= y0 <= y1 <= cy + 700
            areas.append(visible)
            pen.value = 0
            bounds = BoundsPen(None)
    return tuple(areas)


def test_seed_has_playable_target(machine: Machine):
    assert len(set(TARGETS)) == len(TARGETS) == 64
    assert target(0) == (190, 94)
    assert len({target(seed) for seed in range(64)}) == 64
    varied = HBFont(machine[2].face)
    for seed in range(64):
        x, y = target(seed)
        program = f"$game radar {seed};"
        opening = radar(machine, program)
        varied.set_variations({"CURX": x, "CURY": y})
        if seed in (0, 42):
            assert opening == radar((machine[0], machine[1], varied, machine[3]), program)
        assert signal_level(machine, seed) == expected_level(128, 128, x, y)
        assert signal_level(machine, seed, varied) == 5
        assert sum(item[3] for item in opening) == 12800
        positions = {name: (px, py) for name, px, py, *_ in opening}
        left, _ = positions["radar.panel"]
        assert positions[f"radar.signal{TARGETS.index(target(seed))}"][0] == left
        inks = [item for item in opening if item[0].startswith("radar.ink")]
        assert [item[0] for item in inks] == ink_names(seed)
        assert all(item[3:] == (0, 0) for item in inks)
        assert f"radar.cursor{TARGETS.index(target(seed))}" in positions


def test_fireworks_rings_seed(machine: Machine):
    font = HBFont(machine[2].face)
    for seed in range(64):
        x, y = target(seed)
        names = ink_names(seed)
        opening = [visible_contours(machine, font, name, 128, 128) for name in names]
        locked = [visible_contours(machine, font, name, x, y) for name in names]
        boundary = [visible_contours(machine, font, name, x + 4, y) for name in names]
        moved = [visible_contours(machine, font, name, x + 5, y) for name in names]

        assert any(opening[0]) and not any(opening[1]) and not any(opening[2])
        assert all(any(layer) for layer in locked)
        # The initially visible ring contours collapse, while other contours
        # in the first layer open into fireworks.
        assert all(before != after for before, after in zip(opening[0], locked[0], strict=True))
        assert boundary == locked
        assert moved == opening
        cursor = f"radar.cursor{TARGETS.index(target(seed))}"
        assert any(visible_contours(machine, font, cursor, 128, 128))
        assert not any(visible_contours(machine, font, cursor, x, y))
        assert any(visible_contours(machine, font, cursor, x + 5, y))


def test_treasure_appears_locked_cursor(machine: Machine):
    x, y = target(0)
    center = (1800 + 36 * x, 5450 - 36 * y)
    font = HBFont(machine[2].face)
    for name in ink_names(0):
        assert any(visible_contours(machine, font, name, x, y, center))


def test_fireworks_across_axis_default(machine: Machine):
    # A target at x=130 straddles the default axis coordinate inside its lock.
    seed = next(n for n in range(64) if target(n)[0] == 130)
    _, y = target(seed)
    names = ink_names(seed)
    font = HBFont(machine[2].face)
    for x, yy in ((126, y), (128, y), (130, y), (134, y), (130, y - 4), (130, y + 4)):
        assert all(any(visible_contours(machine, font, name, x, yy)) for name in names)
    for x, yy in ((125, y), (135, y), (130, y - 5), (130, y + 5)):
        assert not any(visible_contours(machine, font, names[1], x, yy))


def test_signal_across_default_extremes(machine: Machine):
    seed = next(n for n in range(64) if target(n)[0] == 130)
    tx, ty = target(seed)
    font = HBFont(machine[2].face)
    for x in (0, 50, 80, 102, 118, 125, 126, 128, 130, 134, 135, 142, 158, 180, 210, 255):
        font.set_variations({"CURX": x, "CURY": ty})
        assert signal_level(machine, seed, font) == expected_level(x, ty, tx, ty)


def test_text_seed_and_replay(machine: Machine):
    assert radar(machine, "$game radar 0;") == radar(machine)
    x, y = target(42)
    instance = at(machine, x, y)
    locked = radar(instance, "$game radar 42;")
    assert signal_level(instance, 43) < 5
    assert radar(instance, "$game radar  0042  ;") == locked
    assert radar(instance, "$game radar 106;") == locked
    assert radar(instance, "$game radar 4294967338;") == locked
    assert radar(instance, "$game radar 9;game radar 42;") == locked
    assert radar(at(machine, x, y, HIST=1, STEP=0), "$game radar 42;game radar 9;") == locked
    assert not radar(instance, "$game radar 42;cls;")


def test_games_replace_each_other(machine: Machine):
    def game_ink(program: str, prefix: str) -> list[tuple[str, int, int, int, int]]:
        return [item for item in shape(machine, program) if item[0].startswith(prefix)]

    radar_42 = radar(machine, "$game radar 42;")
    bow_42 = game_ink("$game bow 42;", "bow.")
    assert radar(machine, "$game bow 42;game radar 42;") == radar_42
    assert not game_ink("$game bow 42;game radar 42;", "bow.")
    assert game_ink("$game radar 42;game bow 42;", "bow.") == bow_42
    assert not radar(machine, "$game radar 42;game bow 42;")


@pytest.mark.parametrize(
    "argument",
    [
        "radar -1",
        "radar +2",
        "radar 3x",
        "radar 4 5",
        "radar bow",
        "radarx",
        "bowx",
        "unknown",
        "radar42",
    ],
)
def test_invalid_seed_preserves_display(machine: Machine, argument: str):
    program = f"$game radar 42;game {argument};"
    assert screen(machine, program)[0][-2:] == ["> ERR", "$"]
    assert radar(machine, program) == radar(machine, "$game radar 42;")


def test_game_with_replay_and_debugger(machine: Machine):
    locked = at(machine, 190, 94)
    assert radar(machine) == radar(at(machine, 128, 128))
    assert radar(at(machine, 190, 94, HIST=1, STEP=0), "$game radar;cls;") == radar(locked)
    assert not radar(at(machine, 190, 94, HIST=0))
    assert not radar(locked, features={"ss03": True})
    assert shape(locked, "$qr Hi;") == shape(machine, "$qr Hi;")


def test_radar_layers(fonts: tuple[TTFont, TTFont]):
    mono, color = fonts
    layers = color_layers(color)
    inks = ink_names(0)
    for name in ("radar.panel", "radar.cursor0", *inks):
        assert mono["glyf"][name].numberOfContours > 0
        (layer,) = layers[name]
        assert layer.name == name
    assert layers["radar.panel"][0].colorID != layers["radar.cursor0"][0].colorID
    assert len({layers[name][0].colorID for name in inks}) == len(inks)


def test_signal_gradient_and_track(machine: Machine):
    mono, color, *_ = machine
    palette_start = PALETTE_START + COLORS
    assert len(METER_COLORS) == 81
    for palette in color["CPAL"].palettes:
        for index, rgba in enumerate(METER_COLORS):
            entry = palette[palette_start + index]
            assert (entry.red, entry.green, entry.blue, entry.alpha) == tuple(
                round(component * 255) for component in rgba
            )
        for index, expected in (
            (0, (22, 93, 176)),
            (20, (0, 168, 198)),
            (40, (31, 157, 85)),
            (60, (232, 178, 35)),
            (79, (242, 113, 38)),
        ):
            entry = palette[palette_start + index]
            assert all(
                abs(actual - ideal) <= 8
                for actual, ideal in zip(
                    (entry.red, entry.green, entry.blue), expected, strict=True
                )
            )
        track = palette[palette_start + 80]
        assert (track.red, track.green, track.blue) == (220, 228, 236)

    for seed in range(64):
        index = TARGETS.index(target(seed))
        layers = color_layers(color)[f"radar.signal{index}"]
        assert [layer.name for layer in layers[:-1]] == [f"radar.gradient{i}" for i in range(80)]
        assert [layer.colorID for layer in layers] == list(range(palette_start, palette_start + 81))
        assert layers[-1].name == f"radar.track{index}"
    for i in range(80):
        glyph = color["glyf"][f"radar.gradient{i}"]
        assert (glyph.xMin, glyph.xMax) == (3700 + 105 * i - (60 if i else 0), 12100)
        assert (glyph.yMin, glyph.yMax) == (-5000, -4500)
    for seed in (0, 42):
        index = TARGETS.index(target(seed))
        tx, ty = target(seed)
        for dx in (100, 60, 40, 20, 8, 0):
            instance = at(machine, tx - dx, ty)
            level = expected_level(tx - dx, ty, tx, ty)
            assert signal_level(instance, seed) == level
            gid = mono.getGlyphID(f"radar.track{index}")
            for font in instance[2:]:
                pen = BoundsPen(None)
                font.draw_glyph_with_pen(gid, pen)
                x0, y0, x1, y1 = pen.bounds
                assert x0 == pytest.approx(3700 + 1680 * level, abs=0.01)
                assert x1 == 12140
                assert (y0, y1) == (-5040, -4460)


def test_game_display_switches(machine: Machine):
    assert screen(machine, "$game radar;")[0] == ["$ game radar", "> OK", "$"]
    assert screen(machine, "$game extra;")[0] == ["$ game extra", "> ERR", "$"]
    for text in (
        "$game radar",
        "$game extra;",
        "game radar;",
        "$game radar;cls;",
        "$game radar;bye;",
        "$game radar;vga;",
    ):
        assert not radar(machine, text)
    expected = radar(machine)
    for text in (
        "$game radar;game radar;",
        "$qr Hi;game radar;",
        "$vga;game radar;",
        "$game radar;echo hi;",
    ):
        assert radar(machine, text) == expected
    result = shape(machine, "$game radar;qr Hi;")
    assert any(item[0] == "qr.fixed" for item in result)
    assert not any(item[0].startswith("radar.") for item in result)
