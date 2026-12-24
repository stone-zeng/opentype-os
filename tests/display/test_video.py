"""Check guest playback and the actual frames rendered by HarfBuzz."""

import pytest
from fontTools.pens.recordingPen import RecordingPen
from fontTools.varLib.models import supportScalar

from src.display.video import CLIPS, Clip, patterns
from src.display.video.codec import encode_layer, pixel_layers, time_windows
from tests.support.fonts import at
from tests.support.terminal import screen, shape


def movies(machine, command, features=None):
    return [p for p in shape(machine, command, features) if p[0].startswith("video.")]


@pytest.mark.parametrize("mode", ["pixel", "vector"])
def test_playback(machine, mode):
    command = f"$play {mode};"
    expected = [(f"video.{mode}", 30000, -6100, 12800, 0)]
    assert movies(machine, command) == expected
    assert movies(machine, f"$  play   {mode}  ;") == expected
    assert movies(machine, command, {"calt": False})[0][3] == 12800
    assert screen(machine, command)[0][-2] == "> OK"
    assert not movies(machine, command[:-1])
    assert not movies(machine, command, {"ss02": True})
    for prefix in ("game radar;", "game bow 42;", "qr Hi;", "vga;", "play vector;"):
        assert movies(machine, f"${prefix}play {mode};echo ok;") == expected
    for suffix in ("game radar;", "game bow;", "cls;", "bye;", "qr Hi;", "vga 1 1 3;"):
        assert not movies(machine, command + suffix)
    instance = at(machine, 0, 255, TIME=880, HIST=1, STEP=0)
    assert movies(instance, command + "cls;") == expected


@pytest.mark.parametrize("arg", ["", " pixels", " Vector", " pixel2", " vector 1", " unknown"])
def test_bad_play_preserves_screen(machine, arg):
    command = f"$play pixel;play{arg};"
    assert screen(machine, command)[0][-2] == "> ERR"
    assert movies(machine, command) == movies(machine, "$play pixel;")


def test_merge_identical_runs():
    assert pixel_layers(["aaab", "aaab", "aabb"]) == {
        "a": [[(0, 0), (3, 0), (3, 2), (0, 2)], [(0, 2), (2, 2), (2, 3), (0, 3)]],
        "b": [[(3, 0), (4, 0), (4, 2), (3, 2)], [(2, 2), (4, 2), (4, 3), (2, 3)]],
    }


def draw(tt, font, name):
    pen = RecordingPen()
    font.draw_glyph_with_pen(tt.getGlyphID(name), pen)
    return [(op, tuple((round(x), round(y)) for x, y in points)) for op, points in pen.value]


def test_pixel_calibration(machine):
    # Reconstruct the indexed grid from the actual color layers.
    tt, color = machine[:2]
    layers = color["COLR"].ColorLayers["video.pixel"]
    font = at(machine, 128, 128, TIME=500)[3]
    grid = [bytearray(128) for _ in range(96)]
    for layer in layers:
        if ".image." not in layer.name:
            continue
        ink = layer.name.split(".")[-1].encode()
        for op, args in draw(tt, font, layer.name):
            if op == "moveTo":
                points = []
            if op != "closePath":
                assert op in ("moveTo", "lineTo")
                points.extend(args)
                continue
            xs, ys = zip(*points, strict=True)
            assert all(x % 100 == 0 for x in xs)
            assert all((5350 - y) % 100 == 0 for y in ys)
            left, right = min(xs) // 100, max(xs) // 100
            top, bottom = (5350 - max(ys)) // 100, (5350 - min(ys)) // 100
            for y in range(top, bottom):
                grid[y][left:right] = ink * (right - left)
    assert [row.decode() for row in grid] == patterns.pixel_frame(0)


def test_vector_calibration(machine):
    tt, _, mono, color = machine
    name = "video.vector.image.c"
    curves = draw(tt, mono, name)
    assert curves == draw(tt, color, name)
    assert any(op == "qCurveTo" for op, _ in curves)
    assert curves == draw(tt, at(machine, 0, 255, TIME=1000)[2], name)


def test_checkpoint_windows():
    checkpoints = [(1, 0), (1, 0), (1, 2), (2, 0)]
    assert list(time_windows(checkpoints)) == [
        (0, 8191, (1, 0)),
        (8192, 12287, (1, 2)),
        (12288, 16384, (2, 0)),
    ]


def test_empty_timeline_and_malformed_paths():
    with pytest.raises(ValueError):
        Clip.pixels({}, "", lambda i: [], count=0)
    with pytest.raises(ValueError):
        Clip.pixels({}, "", lambda i: [], fps=0)
    with pytest.raises(ValueError):
        encode_layer([], 0)
    for path in ([], [(0, 0)], [(0, 0), (1, 2, 3)]):
        with pytest.raises(ValueError):
            encode_layer([[path]], 0)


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
        frames = [source.frame(i).get("x", []) for i in range(source.count)]
        glyph, changes = encode_layer(frames, 0)
        for i, frame in enumerate(frames):
            t = (i + 0.5) / source.count
            actual = list(glyph.coordinates)
            for change in changes:
                scale = supportScalar({"TIME": t}, change.axes)
                actual = [
                    (x + dx * scale, y + dy * scale)
                    for (x, y), (dx, dy) in zip(actual, change.coordinates[:-4], strict=True)
                ]
            expected = [
                (100 * seg[j], -100 * seg[j + 1])
                for contour in frame
                for seg in contour
                for j in range(0, len(seg), 2)
            ]
            expected += [(0, 0)] * (len(actual) - len(expected))
            assert [(round(x), round(y)) for x, y in actual] == expected


@pytest.mark.parametrize("mode", ["pixel", "vector"])
def test_time_axis(machine, mode):
    # Each step replaces the entire counter with no intermediate shape.
    tt = machine[0]
    name = f"video.{mode}.ui.white"

    def frame(x, y, time):
        _, _, mono, color = at(machine, x, y, TIME=time)
        result = draw(tt, mono, name)
        assert result == draw(tt, color, name)
        return tuple(result)

    assert frame(255, 0, 0) == frame(0, 255, 20) != frame(0, 0, 21)
    assert frame(128, 128, 499) != frame(128, 128, 500)
    assert frame(255, 255, 980) == frame(0, 0, 1000)
    assert len({frame(0, 0, (i + 0.5) * 1000 / 48) for i in range(48)}) == 48


@pytest.mark.parametrize("clip", CLIPS.values(), ids=lambda clip: clip.mode)
def test_composite_and_color_layers(machine, clip):
    tt, color = machine[:2]
    name = "video." + clip.mode
    components = tt["glyf"][name].getComponentNames(tt["glyf"])
    layers = [layer.name for layer in color["COLR"].ColorLayers[name]]
    images = [f"{name}.image.{key}" for key in clip.palette]
    assert layers[: len(images)] == images
    # Calibration cards are static. Only the transport needs variation data.
    assert all(not tt["gvar"].variations[image] for image in images)
    assert set(components) <= set(layers)
    assert f"{name}.ui.white" in components
    first = at(machine, 128, 128, TIME=0)[2]
    last = at(machine, 128, 128, TIME=1000)[2]
    for part in (name, name + ".ui.mint", name + ".ui.white"):
        assert draw(tt, first, part) != draw(tt, last, part)
