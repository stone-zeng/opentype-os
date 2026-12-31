"""Check capacity accounting against compiled table and source image sizes."""

from functools import cache
from pathlib import Path
from struct import unpack_from

import pytest
from fontTools.ttLib import TTFont

from src.font.packing import Capacity, group_glyph_names, inspect, rom_capacity
from src.machine import brainfuck
from src.machine.isa import BASE, SIZE
from src.machine.shell import assemble
from tests.support.fonts import COLOR_FONT, MONO_FONT


@cache
def _inspect(path: Path) -> Capacity:
    return inspect(path)


def test_glyph_name_groups_count_name():
    names = [".notdef", "pc_0", "pc_1", "video0_1", "tty.ink", "plain"]
    assert group_glyph_names(names) == {".notdef": 1, "pc": 2, "video": 1, "tty": 1, "plain": 1}


def test_source_rom_linker_boundary():
    report = rom_capacity()
    shell = assemble().link()
    bf = brainfuck.assemble().link(len(shell) + 1)
    assert (report.shell_bytes, report.brainfuck_bytes, report.separator_bytes) == (
        len(shell),
        len(bf),
        1,
    )
    assert report.remaining_bytes == SIZE - BASE - 1 - len(shell) - 1 - len(bf)
    assert report.remaining_bytes >= 64


def test_gsub_region_glyph_groups(fonts: tuple[TTFont, TTFont]):
    report = _inspect(MONO_FONT)
    # The 48×24 terminal grid (with ss11 shifted cell bases and ss11-ss13) uses ~61,200 glyphs.
    assert report.glyphs < 61_500
    assert report.glyph_groups["llm"] <= 5_400
    # Keep the browser within 75 physical records of the repacked VM.
    assert report.lookup_records < 3_804 + 75
    assert report.gsub_bytes <= 9 * 1024**2
    assert report.lookup_head_bytes <= 65_000
    assert report.max_extension_offset <= 65_000
    assert report.referenced_subtables <= 15_500
    font = fonts[0]
    data = font.getTableData("GSUB")
    assert report.glyph_groups == group_glyph_names(font.getGlyphOrder())
    lookup_start = unpack_from(">H", data, 8)[0]
    version = unpack_from(">I", data)[0]
    variations = unpack_from(">I", data, 10)[0] if version >= 0x10001 else 0
    assert sum(report.glyph_groups.values()) == report.glyphs
    assert report.gsub_prefix_bytes == lookup_start
    assert report.gsub_trailing_bytes == (len(data) - variations if variations else 0)
    assert report.gsub_lookup_metadata_bytes >= report.lookup_head_bytes
    assert report.gsub_lookup_body_bytes > 0
    assert (
        sum(
            (
                report.gsub_prefix_bytes,
                report.gsub_lookup_metadata_bytes,
                report.gsub_lookup_body_bytes,
                report.gsub_trailing_bytes,
            )
        )
        == report.gsub_bytes
        == len(data)
    )


@pytest.mark.parametrize("path", [MONO_FONT, COLOR_FONT], ids=["monochrome", "color"])
def test_font_capacity(path: Path):
    report = _inspect(path)
    assert 0 < report.glyphs <= 65535
    assert report.post_custom_remaining is not None
    assert report.post_custom_remaining > 0
    assert 0 < report.lookup_records < report.lookup_indices
    assert report.referenced_subtables < 16384
    assert report.reorder_space >= 0
