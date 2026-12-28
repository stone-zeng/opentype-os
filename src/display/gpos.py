"""Build the display's shared GPOS positioning tables."""

from typing import cast

from fontTools.otlLib.builder import buildLookup, buildPairPosClassesSubtable, buildValue
from fontTools.ttLib import TTFont, newTable
from fontTools.ttLib.tables.G_P_O_S_ import table_G_P_O_S_
from fontTools.ttLib.tables.otBase import BaseTable

from src.display.framebuffer import TILE, Framebuffer
from src.font.ot import ot, record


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
    lookup.append(cast(BaseTable, buildLookup([shift], table="GPOS")))
    lookup.append(video.terminal.position(font))
    lookup.append(video.glyphs.position(font, video))
    gpos = cast(table_G_P_O_S_, newTable("GPOS"))
    lang = record(ot.LangSys, LookupOrder=None, ReqFeatureIndex=65535, FeatureIndex=[0, 1])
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
                    ("calt", [len(lookup) - 3]),
                    (
                        "mark",
                        [0, 1, qr_position, browser_position, len(lookup) - 2, len(lookup) - 1],
                    ),
                )
            ],
        ),
        LookupList=record(ot.LookupList, Lookup=lookup),
    )
    font["GPOS"] = gpos
