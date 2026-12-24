"""Paths and cached data for built fonts."""

from functools import cache
from pathlib import Path

import uharfbuzz as hb

from src import ROOT

BUILD = ROOT / "build"
MONO_FONT = BUILD / "opentype-os.ttf"
COLOR_FONT = BUILD / "opentype-os-colr.ttf"


@cache
def font_data(path: Path) -> bytes:
    return path.read_bytes()


def at(machine, x, y, **replay):
    """Set the cursor axes on fresh fonts, keeping the shared fixture unchanged."""
    tt, color_tt, mono, color = machine
    fonts = hb.Font(mono.face), hb.Font(color.face)
    for font in fonts:
        font.set_variations({"CURX": x, "CURY": y, **replay})
    return tt, color_tt, *fonts
