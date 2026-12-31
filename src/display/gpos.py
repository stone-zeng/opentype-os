"""Build the display's shared GPOS positioning tables."""

from typing import cast

from fontTools.otlLib.builder import (
    buildLookup,
    buildPairPosClassesSubtable,
    buildSinglePosSubtable,
    buildValue,
)
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables.G_P_O_S_ import table_G_P_O_S_
from fontTools.ttLib.tables.otBase import BaseTable

from src.display.framebuffer import MARGIN, PITCH, SIDE, TILE, Framebuffer
from src.display.terminal import COLUMNS, DEBUG_COLUMNS
from src.font.ot import ot, record
from src.font.outlines import ADVANCE

VIDEO_EXTENT = SIDE * PITCH
IGNORE_MARKS = 8


def pixel_lookups(video: Framebuffer, font: TTFont) -> list[BaseTable]:
    """Position packed bars and unpacked pixel rows within each column."""
    # A solid bar needs only one pair adjustment. For unpacked pages,
    # use a single placement per pixel, with one common coverage for
    # the entire RGB332 palette.
    spans = tuple(video.span.values())
    bars = buildPairPosClassesSubtable(
        {
            ((marker,), spans): (None, buildValue({"YPlacement": video.top((j + 1) * TILE)}))
            for j, marker in video.block.items()
        },
        font.getReverseGlyphMap(),
    )
    lookup = [cast(BaseTable, buildLookup([bars], table="GPOS"))]
    pixel = record(ot.Coverage, glyphs=list(video.mem.values()))
    rules = []
    pixel_class = len(video.block) + 1
    for j in video.block:
        records = []
        for i in range(TILE):
            placement = video.top(j * TILE + i + 1)
            if not placement:
                continue
            sub = record(
                ot.SinglePos,
                Format=1,
                Coverage=pixel,
                ValueFormat=2,
                Value=buildValue({"YPlacement": placement}),
            )
            lookup.append(cast(BaseTable, buildLookup([sub], table="GPOS")))
            records.append(
                record(ot.PosLookupRecord, SequenceIndex=i + 1, LookupListIndex=len(lookup))
            )
        rule = record(ot.PosClassRule, Class=[pixel_class] * TILE, PosLookupRecord=records)
        rules.append(record(ot.PosClassSet, PosClassRule=[rule]))
    context = record(
        ot.ContextPos,
        Format=2,
        Coverage=record(ot.Coverage, glyphs=list(video.block.values())),
        ClassDef=record(
            ot.ClassDef,
            classDefs={k: i + 1 for i, k in video.block.items()}
            | dict.fromkeys(video.mem.values(), pixel_class),
        ),
        PosClassSet=[None, *rules],
    )
    lookup.insert(0, cast(BaseTable, buildLookup([context], table="GPOS")))
    return lookup


def install(video: Framebuffer, font: TTFont) -> None:
    """Install display, browser, terminal and inline bitmap positioning."""
    reverse = font.getReverseGlyphMap()
    tty = video.terminal
    lookup = pixel_lookups(video, font)
    # Align every pixel, bar and unopened column with the first prompt.
    # Keep the original centered scanout when calt is switched off.
    # Place the QR marks before shifting all display ink together.
    qr_position = len(lookup)
    lookup.append(video.qr.position(font))
    browser_position = len(lookup)
    lookup.append(video.browser.layout.position(font))
    shift = record(
        ot.SinglePos,
        Format=1,
        Coverage=record(
            ot.Coverage,
            glyphs=sorted(
                video.layers.keys() | set(video.glyphs.tiles.values()), key=font.getGlyphID
            ),
        ),
        ValueFormat=2,
        Value=buildValue({"YPlacement": 650 - video.top(0)}),
    )
    shift_pos = len(lookup)
    lookup.append(cast(BaseTable, buildLookup([shift], table="GPOS")))
    # ss11: center VGA horizontally above the active terminal width and pad
    # the trailing width marker so total run advance stays equal to terminal width.
    center_32 = (COLUMNS * ADVANCE - VIDEO_EXTENT) // 2
    center_48 = (DEBUG_COLUMNS * ADVANCE - VIDEO_EXTENT) // 2
    vga_center = buildPairPosClassesSubtable(
        {
            ((tty.width,), (video.space,)): (
                buildValue({"XAdvance": -COLUMNS * ADVANCE}),
                buildValue({"XAdvance": center_32 - MARGIN}),
            ),
            ((tty.width_48,), (video.space,)): (
                buildValue({"XAdvance": -DEBUG_COLUMNS * ADVANCE}),
                buildValue({"XAdvance": center_48 - MARGIN}),
            ),
        },
        reverse,
    )
    vga_center_pos = len(lookup)
    lookup.append(cast(BaseTable, buildLookup([vga_center], flags=IGNORE_MARKS, table="GPOS")))
    vga_tail = buildSinglePosSubtable(
        {
            video.tail_32: buildValue({"XAdvance": center_32}),
            video.tail_48: buildValue({"XAdvance": center_48}),
        },
        reverse,
    )
    vga_tail_pos = len(lookup)
    lookup.append(cast(BaseTable, buildLookup([vga_tail], table="GPOS")))
    tty_pos = len(lookup)
    lookup.append(tty.position(font))
    glyphs_pos = len(lookup)
    lookup.append(video.glyphs.position(font, video))
    gpos = cast(table_G_P_O_S_, newTable("GPOS"))
    lang = record(ot.LangSys, LookupOrder=None, ReqFeatureIndex=65535, FeatureIndex=[0, 1, 2])
    script = record(ot.Script, DefaultLangSys=lang, LangSysRecord=[])
    gpos.table = record(
        ot.GPOS,
        Version=0x10000,
        ScriptList=record(
            ot.ScriptList,
            ScriptRecord=[
                record(ot.ScriptRecord, ScriptTag=s, Script=script) for s in ("DFLT", "latn")
            ],
        ),
        FeatureList=record(
            ot.FeatureList,
            FeatureRecord=[
                record(
                    ot.FeatureRecord,
                    FeatureTag=tag,
                    Feature=record(ot.Feature, FeatureParams=None, LookupListIndex=indices),
                )
                for tag, indices in (
                    ("calt", [shift_pos]),
                    (
                        "mark",
                        [0, 1, qr_position, browser_position, tty_pos, glyphs_pos],
                    ),
                    ("ss11", [vga_center_pos, vga_tail_pos]),
                )
            ],
        ),
        LookupList=record(ot.LookupList, Lookup=lookup),
    )
    font["GPOS"] = gpos
