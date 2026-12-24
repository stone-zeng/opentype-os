"""Fixtures shared by tests across domains."""

from io import BytesIO

import pytest
import uharfbuzz as hb
from fontTools.ttLib import TTFont

from tests.support.fonts import COLOR_FONT, MONO_FONT, font_data


@pytest.fixture(scope="session")
def fonts():
    with (
        TTFont(BytesIO(font_data(MONO_FONT))) as mono,
        TTFont(BytesIO(font_data(COLOR_FONT))) as color,
    ):
        yield mono, color


@pytest.fixture(scope="session")
def machine(fonts):
    mono, color = fonts
    return (
        mono,
        color,
        hb.Font(hb.Face(font_data(MONO_FONT))),
        hb.Font(hb.Face(font_data(COLOR_FONT))),
    )


@pytest.fixture(scope="session")
def machine_font(fonts) -> tuple[bytes, list[str]]:
    return font_data(MONO_FONT), fonts[0].getGlyphOrder()


@pytest.fixture(scope="session")
def color_font(fonts):
    return fonts[1]
