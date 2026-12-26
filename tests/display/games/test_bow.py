"""Play the compiled archery game and inspect its variable outlines."""

from itertools import groupby

import pytest
from fontTools.pens.areaPen import AreaPen
from fontTools.pens.recordingPen import RecordingPen

from tests.support.fonts import HBFont, Machine, at, color_layers
from tests.support.terminal import screen, shape


def boards(
    machine: Machine, program: str, features: dict[str, bool] | None = None
) -> list[tuple[str, int, int, int, int]]:
    return [p for p in shape(machine, program, features) if p[0].startswith("bow.")]


def test_bow_commands_and_screen_lifetime(machine: Machine):
    expected = [
        ("bow.offset210", 30000, 0, 6500, 0),
        ("bow.board210_190", 36500, -6100, 6300, 0),
    ]
    assert boards(machine, "$game bow;") == boards(machine, "$game bow 0;")
    assert boards(machine, "$game bow 42;") == boards(machine, "$  game  bow  0042  ;") == expected
    assert boards(machine, "$game bow 4294967338;") == expected
    assert boards(machine, "$game bow 65578;") == expected
    assert sum(p[3] for p in boards(machine, "$game bow 42;", {"calt": False})) == 12800
    for prefix in ("game radar 42;", "game bow;", "vga;", "qr Hi;"):
        assert boards(machine, f"${prefix}game bow 42;echo hi;") == expected
    for suffix in ("cls;", "bye;", "game radar;", "vga;", "qr Hi;"):
        assert not boards(machine, f"$game bow 42;{suffix}")
    assert boards(at(machine, 128, 128, HIST=1, STEP=0), "$game bow 42;game radar;") == expected
    assert not boards(machine, "$game bow 42;", {"ss03": True})
    assert not boards(machine, "$game bow 42")
    assert screen(machine, "$mkdir d;cd d;game bow 42;game radar;pwd;")[0][-2] == "> /d"


@pytest.mark.parametrize(
    "command",
    ["game bow -1", "game bow +1", "game bow 2 3", "game bow 42a", "game bow radar"],
)
def test_invalid_bow_preserves_game(machine: Machine, command: str):
    text = f"$game bow;{command};"
    assert screen(machine, text)[0][-2] == "> ERR"
    assert boards(machine, text) == boards(machine, "$game bow;")


def target(seed: int) -> tuple[int, int]:
    mixed = 79 * seed * (10 * seed + 3)
    folded = mixed ^ (mixed >> 4)
    return 15 + 15 * (folded & 15), 10 + 15 * ((folded >> 8) & 15)


def test_seeded_double_hits(machine: Machine):
    seeds = {}
    for seed in range(65536):
        seeds.setdefault(target(seed), seed)
    assert len(seeds) == 256
    assert target(42) == (210, 190)
    assert target(53279) == (210, 160)
    assert boards(machine, "$game bow 53279;")[-1][0] == "bow.board210_160"
    for (x, y), seed in seeds.items():
        program = f"$game bow {seed};"
        origin = 4400 + 10 * x
        board = f"bow.board{x}_{y}"
        assert boards(machine, program) == [
            (f"bow.offset{x}", 30000, 0, origin, 0),
            (board, 30000 + origin, -6100, 12800 - origin, 0),
        ]
        gid = machine[0].getGlyphID(f"bow.hit{x}_{y}")
        for a, b, hit in (
            (128, 128, False),
            (x, y, True),
            (x - 6, y + 6, True),
            (x - 7, y, False),
            (x, y + 7, False),
        ):
            for font in at(machine, a, b)[2:]:
                pen = AreaPen(None)
                font.draw_glyph_with_pen(gid, pen)
                assert (abs(pen.value) > 1) == hit, (x, y, a, b)


def test_ring_and_trail_paint_order(machine: Machine):
    mono, color = machine[:2]
    board = "bow.board210_190"
    parts = mono["glyf"][board].getComponentNames(mono["glyf"])
    assert parts == [
        "bow.field210",
        "bow.target210",
        "bow.back190",
        "bow.start210",
        "bow.trail210_190.0",
        "bow.trail210_190.1",
        "bow.trail210_190.2",
        "bow.front190",
        "bow.hit210_190",
    ]
    layers = color_layers(color)[board]
    # The entire scene must be painted in a single COLR base glyph.
    groups = [
        next(name for name in parts if layer.name == name or layer.name.startswith(name + "."))
        for layer in layers
    ]
    assert [key for key, _ in groupby(groups)] == parts
    trail = [layer for layer in layers if layer.name.startswith(("bow.start", "bow.trail"))]
    for palette in color["CPAL"].palettes:
        colors = [palette[layer.colorID] for layer in trail]
        assert len({c.hex() for c in colors}) == len(trail) == 8
        assert colors[0].blue > colors[0].red and colors[-1].red > colors[-1].blue


def dashes(machine: Machine, font: HBFont, tx: int, ty: int):
    parts = [f"bow.start{tx}", *(f"bow.trail{tx}_{ty}.{i}" for i in range(3))]
    pen = RecordingPen()
    for part in parts:
        font.draw_glyph_with_pen(machine[0].getGlyphID(part), pen)
    start = 0
    for end, (op, _) in enumerate(pen.value):
        if op == "closePath":
            yield pen.value[start:end]
            start = end + 1


@pytest.mark.parametrize(
    "x,y", [(0, 0), (0, 255), (255, 0), (255, 255), (128, 128), (50.5, 183), (210, 190)]
)
def test_bezier_and_integrated_tip(machine: Machine, x: float, y: int):
    reach, height = 4000 + 20 * x, 2000 + 20 * y

    def point(v: float) -> tuple[float, float]:
        return -4100 + reach * v, -2350 + 4 * height * v * (1 - v)

    for font in at(machine, x, y)[2:]:
        arc = list(dashes(machine, font, 210, 190))
        assert len(arc) == 20
        for i, dash in enumerate(arc):
            (control1, end1), (control2, start2) = [args for op, args in dash if op == "qCurveTo"]
            start1, end2 = dash[0][1][0], dash[-3][1][0]
            t = (i + 0.18) / 20
            u = 0.983 if i == 19 else (i + 0.82) / 20

            px, py = point(t)
            control = px + reach * (u - t) / 2, py + 2 * height * (1 - 2 * t) * (u - t)
            for first, second, expected in (
                (start1, start2, point(t)),
                (control1, control2, control),
                (end1, end2, point(u)),
            ):
                center = tuple((a + b) / 2 for a, b in zip(first, second, strict=True))
                assert center == pytest.approx(expected, abs=1.5)
        assert arc[-1][3][1][0] == pytest.approx((reach - 4100, -2350), abs=1)


@pytest.mark.parametrize(
    "seed,x,y,visible",
    [
        (42, 210, 190, 20),
        (42, 210, 170, 10),
        (42, 210, 210, 10),
        (42, 210, 145, 20),
        (42, 210, 235, 20),
        # With seed 46 the default outline is already clipped.
        (46, 128, 128, 10),
        (46, 135, 100, 20),
        (46, 210, 135, 8),
        (53279, 112, 146, 13),
        (53279, 112, 145, 20),
        (53279, 112, 215, 13),
        (53279, 128, 146, 12),
        (53279, 0, 146, 20),
    ],
)
def test_rim_stops_arrow_no_hairlines(machine: Machine, seed: int, x: int, y: int, visible: int):
    tx, ty = target(seed)
    for font in at(machine, x, y)[2:]:
        arc = list(dashes(machine, font, tx, ty))
        assert len(arc) == 20
        for i, dash in enumerate(arc):
            points = [pt for _, args in dash for pt in args]
            span = max(max(axis) - min(axis) for axis in zip(*points, strict=True))
            if i < visible:
                assert span > 100
            else:
                # Each hidden contour should fit within rounding error of a
                # point. A curve with zero area can still paint a hairline.
                assert span < 2, (i, span)
