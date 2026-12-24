"""The shell selects static foreground pixels in both fonts."""

from fontTools.misc.roundTools import otRound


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
