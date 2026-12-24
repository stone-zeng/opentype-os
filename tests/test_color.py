"""Check color tables and the resulting glyphs in the built font."""

from collections.abc import Iterator
from pathlib import Path

import pytest
import uharfbuzz as hb
from fontTools.ttLib import TTFont

FONT = Path(__file__).resolve().parent.parent / "build" / "opentype-os-colr.ttf"


@pytest.fixture(scope="module")
def color_font() -> Iterator[TTFont]:
    font = TTFont(FONT)
    yield font
    font.close()


def test_color_layers_and_palettes(color_font: TTFont) -> None:
    colr = color_font["COLR"]
    cpal = color_font["CPAL"]
    assert colr.version == 0
    assert len(cpal.palettes) == 2
    assert cpal.paletteTypes == [1, 2]
    assert all(len(palette) >= 7 for palette in cpal.palettes)
    for palette in cpal.palettes:
        assert len({palette[index].hex() for index in (0, 2, 6)}) == 3

    expected = {
        "prompt": 0,
        "divider": 0,
        "separator": 0,
        **{f"value{i}": 2 for i in range(256)},
        **dict.fromkeys(("overrun", "waiting", "full", "watchdog", "errorB", "invalid", "more"), 6),
    }
    assert set(expected) <= set(colr.ColorLayers)
    for name, palette_index in expected.items():
        layers = colr.ColorLayers[name]
        assert len(layers) == 1
        layer = layers[0]
        assert layer.name == name
        assert layer.colorID == palette_index
        assert color_font["hmtx"][name][0] == color_font["hmtx"][layer.name][0]
        assert color_font["glyf"][name].numberOfContours != 0

    assert color_font["hmtx"]["prompt"][0] == 600
    assert color_font["hmtx"]["divider"][0] == 3000
    assert color_font["hmtx"]["separator"][0] == 1800
    assert all(color_font["hmtx"][f"value{i}"][0] == 1200 for i in range(256))
    assert not ({"literal65", "dout65"} & set(colr.ColorLayers))


def test_color_glyphs_are_selected_by_shaping(color_font: TTFont) -> None:
    data = FONT.read_bytes()
    font = hb.Font(hb.Face(data))  # type: ignore
    buffer = hb.Buffer()  # type: ignore
    buffer.add_str("~write p -OH;run p;")
    buffer.guess_segment_properties()
    hb.shape(font, buffer, {"calt": False})  # type: ignore
    selected = [color_font.getGlyphName(info.codepoint) for info in buffer.glyph_infos]
    assert "prompt" in selected
    assert "divider" in selected
    assert "separator" in selected
    assert selected.count("value255") == 4
    assert "dout79.success" in selected and "dout75.success" in selected  # Shell OK
    output = selected[selected.index("divider") :]
    assert {name for name in output if name in color_font["COLR"].ColorLayers} == {
        "divider",
        "separator",
        "value255",
        "dout79.success",
        "dout75.success",
    }
