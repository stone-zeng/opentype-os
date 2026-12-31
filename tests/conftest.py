"""Fixtures shared by tests across domains."""

from collections.abc import Generator
from io import BytesIO

import pytest
from fontTools.ttLib import TTFont

from tests.support.fonts import COLOR_FONT, MONO_FONT, HBFace, HBFont, Machine, font_data


@pytest.fixture(scope="session")
def fonts() -> Generator[tuple[TTFont, TTFont]]:
    with (
        TTFont(BytesIO(font_data(MONO_FONT)), lazy=True) as mono,
        TTFont(BytesIO(font_data(COLOR_FONT)), lazy=True) as color,
    ):
        yield mono, color


@pytest.fixture(scope="session")
def machine(fonts: tuple[TTFont, TTFont]) -> Machine:
    mono, color = fonts
    return (
        mono,
        color,
        HBFont(HBFace(font_data(MONO_FONT))),
        HBFont(HBFace(font_data(COLOR_FONT))),
    )


@pytest.fixture(scope="session")
def color_font(fonts: tuple[TTFont, TTFont]) -> TTFont:
    return fonts[1]
