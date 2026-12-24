"""The shell selects static foreground pixels in both fonts."""

from fontTools.misc.roundTools import otRound

from tests.support.terminal import shape


def test_master_pixel_outlines(fonts):
    for font in fonts:
        assert [axis.axisTag for axis in font["fvar"].axes] == ["HIST", "STEP"]
        for prefix, size in (("paint.dot", 70), ("paint.tile", 1600), ("tty.ink.paint.dot", 70)):
            for level in range(1, 17):
                name = f"{prefix}{256 + level}"
                glyph = font["glyf"][name]
                inset = size * (16 - level) / 32
                near, far = otRound(inset), otRound(size - inset)
                assert (glyph.xMin, glyph.yMin, glyph.xMax, glyph.yMax) == (near, near, far, far)
                assert font["hmtx"][name][0] == 0
                if "COLR" in font:
                    assert name not in font["COLR"].ColorLayers


def test_edge_pixels_touch_one_full_side_at_every_thickness(fonts):
    for font in fonts:
        for prefix, size in (("paint.dot", 70), ("paint.tile", 1600), ("tty.ink.paint.dot", 70)):
            for level in range(1, 16):
                width = otRound(size * level / 16)
                bounds = [
                    (0, 0, width, size),
                    (size - width, 0, size, size),
                    (0, size - width, size, size),
                    (0, 0, size, width),
                ]
                for direction, expected in enumerate(bounds):
                    name = f"{prefix}{272 + 15 * direction + level}"
                    glyph = font["glyf"][name]
                    assert (glyph.xMin, glyph.yMin, glyph.xMax, glyph.yMax) == expected
                    assert font["hmtx"][name][0] == 0
                    if "COLR" in font:
                        assert name not in font["COLR"].ColorLayers


def test_weight_preview_grows_into_the_counter(machine):
    # The two shoulders touch the top as well as the sides. All ten new
    # pixels should extend the side strokes horizontally at half weight.
    program = (
        "$axis wght 100 900 500;glyph A 182442427E424200;edit A;master 2;"
        "row 2 ..####..;row 3 .##..##.;row 4 .##..##.;row 6 .##..##.;row 7 .##..##.;"
        "save;cls;type A;show A;"
    )
    result = shape(machine, program)
    for prefix, size in (("tty.ink.paint.dot", 70), ("paint.tile", 1600)):
        pixels = [machine[0]["glyf"][g] for g, *_ in result if g.startswith(prefix)]
        assert len(pixels) == 64
        for row, left in ((1, 3), (2, 2), (3, 2), (5, 2), (6, 2)):
            for col, start in ((left, 0), (7 - left, size // 2)):
                cell = pixels[8 * row + col]
                assert (cell.xMin, cell.xMax) == (start, start + size // 2)
                assert (cell.yMin, cell.yMax) == (0, size)
