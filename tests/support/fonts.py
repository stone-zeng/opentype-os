"""Paths and cached data for built fonts."""

from functools import cache
from pathlib import Path

from src import ROOT

BUILD = ROOT / "build"
MONO_FONT = BUILD / "opentype-os.ttf"
COLOR_FONT = BUILD / "opentype-os-colr.ttf"


@cache
def font_data(path: Path) -> bytes:
    return path.read_bytes()
