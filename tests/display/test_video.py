"""Check guest playback and the actual frames rendered by HarfBuzz."""

from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fontTools.fontBuilder import FontBuilder
from fontTools.pens.pointInsidePen import PointInsidePen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables.otTables import PaintFormat

from src.debugger import history
from src.display.video import CLIPS, Clip, load_clips, naiwa, pixel
from src.display.video.codec import (
    outline,
    pixel_layers,
    playback_variations,
    select_frames,
    time_windows,
)
from src.font.color import Gradient
from src.font.ot import Assembler
from tests.support.fonts import (
    HBFace,
    HBFont,
    HBPaintFuncs,
    Machine,
    at,
    color_layers,
    shape_buffer,
)
from tests.support.terminal import screen, shape


def movies(
    machine: Machine, command: str, features: dict[str, bool] | None = None
) -> list[tuple[str, int, int, int, int]]:
    return [
        p
        for p in shape(machine, command, features)
        if p[0].startswith("video.") and not p[0].startswith("video.tail")
    ]


@pytest.mark.parametrize("mode", ["pixel", "vector", "bad-apple", "naiwa"])
def test_playback(machine: Machine, mode: str):
    command = f"$play {mode};"
    expected = [
        (f"video.{mode}.ui", 20400, -6100, 0, 0),
        (f"video.{mode}.frame0", 20400, -6100, 12800, 0),
    ]
    assert movies(machine, command) == expected
    assert movies(machine, f"$  play   {mode}  ;") == expected
    assert movies(machine, command, {"calt": False})[-1][3] == 12800
    assert screen(machine, command)[0][-2] == "> OK"
    assert not movies(machine, command[:-1])
    assert not movies(machine, command, {"ss02": True})
    for prefix in (
        "game radar;",
        "game bow 42;",
        "qr Hi;",
        "vga;",
        "play pixel;",
        "play vector;",
        "play bad-apple;",
        "play naiwa;",
    ):
        assert movies(machine, f"${prefix}play {mode};echo ok;") == expected
    for suffix in ("game radar;", "game bow;", "cls;", "bye;", "qr Hi;", "vga 1 1 3;"):
        assert not movies(machine, command + suffix)
    instance = at(machine, 0, 255, TIME=880, HIST=1, STEP=0)
    assert movies(instance, command + "cls;") == expected


@pytest.mark.parametrize(
    "arg",
    [
        "",
        " pixels",
        " Vector",
        " pixel2",
        " vector 1",
        " bad",
        " bad-apples",
        " naiwa 1",
        " unknown",
    ],
)
def test_bad_play_preserves_screen(machine: Machine, arg: str):
    command = f"$play pixel;play{arg};"
    assert screen(machine, command)[0][-2] == "> ERR"
    assert movies(machine, command) == movies(machine, "$play pixel;")


def test_calibration_cards_movie_assets(tmp_path: Path):
    clips = load_clips(tmp_path)
    assert set(clips) == {"p", "v", "b", "n"}
    assert [(key, clip.mode, clip.count) for key, clip in clips.items()] == [
        ("p", "pixel", 1),
        ("v", "vector", 1),
        ("b", "bad-apple", 1),
        ("n", "naiwa", 1),
    ]
    assert clips["p"].frame(0) == clips["b"].frame(0)
    assert clips["v"].frame(0) == clips["n"].frame(0)
    assert clips["p"].frame(0) != clips["v"].frame(0)


def test_movie_sources_cards():
    assert CLIPS["p"].count == CLIPS["v"].count == 1
    assert not isinstance(CLIPS["p"].frame, pixel.PixelMovie)
    assert not isinstance(CLIPS["v"].frame, naiwa.NaiwaMovie)
    if isinstance(CLIPS["b"].frame, pixel.PixelMovie):
        assert CLIPS["b"].count > 1
    if isinstance(CLIPS["n"].frame, naiwa.NaiwaMovie):
        assert CLIPS["n"].count > 1


def test_merge_identical_runs():
    assert pixel_layers(["aaab", "aaab", "aabb"]) == {
        "a": [[(0, 0), (3, 0), (3, 2), (0, 2)], [(0, 2), (2, 2), (2, 3), (0, 3)]],
        "b": [[(3, 0), (4, 0), (4, 2), (3, 2)], [(2, 2), (4, 2), (4, 3), (2, 3)]],
    }


def draw(tt: TTFont, font: HBFont, name: str):
    pen = RecordingPen()
    font.draw_glyph_with_pen(tt.getGlyphID(name), pen)
    return [(op, tuple((round(x), round(y)) for x, y in points)) for op, points in pen.value]


def frame_time(i: int, count: int) -> float:
    if i == 0:
        return 0
    if i == count - 1:
        return 1000
    return (i + 0.5) * 1000 / count


@pytest.mark.parametrize(
    ("mode", "key"), [("pixel", "p"), ("vector", "v"), ("bad-apple", "b"), ("naiwa", "n")]
)
def test_rendered_frames(machine: Machine, mode: str, key: str):
    clip = CLIPS[key]
    tt, color = machine[:2]
    for i in sorted({0, clip.count // 3, clip.count // 2, clip.count - 1}):
        instance = at(machine, 128, 128, TIME=frame_time(i, clip.count))
        name = movies(instance, f"$play {mode};")[-1][0]
        paths = clip.frame(i)
        layers = [part.name for part in color_layers(color)[name]]
        assert layers
        if "paper" not in clip.palette:
            assert draw(tt, instance[2], name)
            continue

        # Compare the actual selected outlines, including curve flags and holes.
        ink = paths["black" if mode == "bad-apple" else "mono"]
        assert tt["glyf"][name].getCoordinates(tt["glyf"]) == outline(ink, 5350).getCoordinates(
            None
        )
        if mode == "bad-apple":
            assert layers == ["video.paper", name]
        else:
            assert any(op == "qCurveTo" for op, _ in draw(tt, instance[2], name))
            keys = [k for k in clip.palette if paths.get(k)]
            assert layers == ["video.paper", *(f"{name}.{k}" for k in keys)]
            for palette_key, layer in zip(keys, layers[1:], strict=True):
                actual = color["glyf"][layer].getCoordinates(color["glyf"])
                assert actual == outline(paths[palette_key], 5350).getCoordinates(None)


def test_naiwa_hand_and_foot_outlines():
    # A hand at the side and a foot touching the floor, without a source movie.
    rgb = np.full((96, 128, 3), 255, dtype=np.uint8)
    rgb[5:90, 25:99] = (237, 176, 53)
    rgb[32:54, 78:99] = rgb[74:90, 42:76] = (116, 84, 44)
    frame = naiwa.trace(rgb)
    assert frame["mono"][: len(frame["gold"])] == frame["gold"]

    def inside(layer: str, x: int, y: int) -> bool:
        pen = PointInsidePen(None, (100 * x, -100 * y))
        outline(frame[layer], 0).draw(pen, None)
        return pen.getResult()

    for x, y in [(88, 44), (60, 82)]:
        assert inside("brown", x, y) and not inside("mono", x, y)
    assert inside("mono", 79, 44) and inside("mono", 60, 75)


@pytest.mark.skipif(not isinstance(CLIPS["n"].frame, naiwa.NaiwaMovie), reason="no naiwa.mp4")
def test_naiwa_gradients(machine: Machine):
    clip = CLIPS["n"]
    assert (clip.count, clip.fps) == (154, 10)
    assert clip.frame(0)["green"] and not clip.frame(4)["green"]
    assert clip.frame(22)["white"]  # teeth

    # Exercise HarfBuzz's paint path in addition to checking the flat v0 layers.
    tt = machine[1]
    colr = tt["COLR"].table
    paints = {r.BaseGlyph: r.Paint for r in colr.BaseGlyphList.BaseGlyphPaintRecord}
    funcs = HBPaintFuncs()
    linear, radial = [], []
    funcs.set_linear_gradient_func(lambda line, *_: linear.append(line.color_stops))
    funcs.set_radial_gradient_func(lambda line, *_: radial.append(line.color_stops))
    for i in (0, 22, 80, 143):
        instance = at(machine, 128, 128, TIME=frame_time(i, clip.count))
        name = movies(instance, "$play naiwa;")[-1][0]
        root = paints[name]
        assert root.NumLayers == 2  # paper and the clipped character
        mask = colr.LayerList.Paint[root.FirstLayerIndex + 1]
        assert mask.Glyph == name + ".gold" and mask.Paint.Format == PaintFormat.PaintColrLayers
        instance[3].paint_glyph(tt.getGlyphID(name), funcs, None)
        assert linear and radial
        for layer in color_layers(tt)[name]:
            fill = clip.palette[layer.name.split(".")[-1]]
            if isinstance(fill, Gradient):
                stops = (radial if fill.radial else linear).pop(0)
                assert [s.offset for s in stops] == [0, 0.5, 1]
                assert [bytes(s.color[:3]).hex() for s in stops] == [
                    fill.highlight,
                    fill.midtone,
                    fill.shadow,
                ]
                flat = tt["CPAL"].palettes[0][layer.colorID]
                assert flat.hex().lower() == f"#{fill.midtone}ff"
        assert not linear and not radial


def test_checkpoint_windows():
    checkpoints = [(1, 0), (1, 0), (1, 2), (2, 0)]
    assert list(time_windows(checkpoints)) == [
        (0, 8191, (1, 0)),
        (8192, 12287, (1, 2)),
        (12288, 16384, (2, 0)),
    ]


def test_empty_timeline_malformed_paths():
    with pytest.raises(ValueError):
        Clip.pixels({}, "", lambda i: [], count=0)
    with pytest.raises(ValueError):
        Clip.pixels({}, "", lambda i: [], fps=0)
    assert outline([], 0).numberOfContours == 0
    for path in ([], [(0, 0)], [(0, 0), (1, 2, 3)]):
        with pytest.raises(ValueError):
            outline([path], 0)


def test_custom_sources():
    # Test changes of position, contour count, and segment type without
    # embedding a sample movie in the font.
    rows = [["xxx"], ["x.x"], ["..."], ["xxx"]]
    pixel = Clip.pixels({"x": "000000"}, "x", rows.__getitem__, count=len(rows))
    path = [(1, 0), (2, 4, 3, 0)]
    rect = [(0, 0), (5, 0), (5, 5), (0, 5)]
    paths = [[], [rect], [rect, path], [rect, path, path]]
    vector = Clip("vector", pixel.palette, "x", lambda i: {"x": paths[i]}, count=len(paths))
    for source in [pixel, vector]:
        for i in range(source.count):
            frame = source.frame(i).get("x", [])
            glyph = outline(frame, 5350)
            expected = [
                (round(100 * seg[j]), round(5350 - 100 * seg[j + 1]))
                for contour in frame
                for seg in contour
                for j in range(0, len(seg), 2)
            ]
            assert glyph.numberOfContours == len(frame)
            if frame:
                assert list(glyph.coordinates) == expected


@pytest.mark.parametrize("mode", ["pixel", "vector", "bad-apple", "naiwa"])
def test_time_axis(machine: Machine, mode: str):
    tt = machine[0]
    first = at(machine, 128, 128, TIME=0)[2]
    middle = at(machine, 128, 128, TIME=500)[2]
    last = at(machine, 128, 128, TIME=1000)[2]
    mint, white = f"video.{mode}.ui.mint", f"video.{mode}.ui.white"
    assert tt["gvar"].variations[mint]
    assert not tt["gvar"].variations[white]
    assert draw(tt, first, mint) != draw(tt, middle, mint) != draw(tt, last, mint)
    assert draw(tt, first, white) == draw(tt, middle, white) == draw(tt, last, white)


def test_small_time_selector():
    """Exercise GSUB frame selection even when no source movies exist."""
    assembler = Assembler()
    cpu = SimpleNamespace(a=assembler, g=assembler.glyph)
    timelines = {
        "pixel": ["p0", "p1", "p1", "p3"],
        "vector": ["v0", "v1", "v2"],
        "bad-apple": ["b0", "b1", "b2", "b3", "b4"],
        "naiwa": ["n0", "n1"],
    }
    modes = {"A": "pixel", "B": "vector", "C": "bad-apple", "D": "naiwa"}
    assembler.single({char: "video.select." + mode for char, mode in modes.items()}, tag="rlig")
    selections = select_frames(cpu, timelines)
    assembler.single({"A": "A"}, tag="rvrn")
    names = [
        ".notdef",
        *modes,
        *assembler.glyphs,
        *{name for frames in timelines.values() for name in frames},
    ]
    names = list(dict.fromkeys(names))
    font = FontBuilder(1000, isTTF=True)
    font.setupGlyphOrder(names)
    font.setupCharacterMap({ord(char): char for char in modes})
    font.setupGlyf({name: TTGlyphPen(None).glyph() for name in names})
    font.setupHorizontalMetrics(dict.fromkeys(names, (600, 0)))
    font.setupHorizontalHeader(ascent=800, descent=-200)
    font.setupNameTable({"familyName": "Timeline Test", "styleName": "Regular"})
    font.setupOS2()
    font.setupPost()
    font.setupMaxp()
    font.setupFvar(
        [("HIST", 0, 33, 33, "History"), ("STEP", 0, 65, 65, "Step"), ("TIME", 0, 0, 1000, "Time")],
        [],
    )
    assembler.install(font.font)
    history.install(font.font, playback_variations(font.font, selections))
    data = BytesIO()
    font.font.save(data)
    shaped = HBFont(HBFace(data.getvalue()))
    for text, mode in modes.items():
        for i, expected in enumerate(timelines[mode]):
            shaped.set_variations({"TIME": frame_time(i, len(timelines[mode]))})
            result = shape_buffer(shaped, text)
            assert [font.font.getGlyphName(info.codepoint) for info in result.glyph_infos] == [
                expected
            ]
