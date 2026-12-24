"""Build the OpenType OS font and its native GSUB machine."""

import argparse
import json
from importlib import reload
from pathlib import Path
from shutil import copyfile

from fontTools.fontBuilder import FontBuilder
from fontTools.ttLib.standardGlyphOrder import standardGlyphOrder
from fontTools.ttLib.tables._g_l_y_f import Glyph

from . import ROOT
from .debugger import history
from .display import gpos
from .display.framebuffer import Framebuffer
from .display.video import CLIPS
from .display.video.codec import TIME_MAX, playback_variations
from .font import color, outlines
from .machine import native

OUTPUT = ROOT / "build" / "opentype-os.ttf"
COLOR_OUTPUT = OUTPUT.with_name("opentype-os-colr.ttf")
# 2026-12-23 20:00 UTC+8 in the OpenType epoch.
TIMESTAMP = 3_880_872_000


def setup_glyphs(font: FontBuilder, video: Framebuffer) -> None:
    """Install the shared text, bitmap, display, and zero-advance terminal glyphs."""
    assembler = native.a
    components = outlines.load()
    command_chars = "".join(
        text
        for name, (text, _, _, _) in assembler.glyphs.items()
        if native.input_colors.get(name) == color.Color.COMMAND
    )
    components.update(outlines.load(outlines.BOLD_SOURCE, bold=True, chars=command_chars))
    for name in components:
        assembler.glyph(name, width=outlines.ADVANCE, internal=False)
    # post 2.0 reserves the first 258 name indices, even for unused names.
    names = assembler.glyphs.keys() - set(standardGlyphOrder)
    if len(assembler.glyphs) > 65535 or len(names) + len(standardGlyphOrder) > 65536:
        raise ValueError("Glyph or post name limit exceeded. Reduce the video frame rate.")
    font.setupGlyphOrder(list(assembler.glyphs))
    font.setupCharacterMap(native.cmap)
    glyphs: dict[str, Glyph] = dict(components)
    metrics: dict[str, tuple[int, int]] = {
        name: (outlines.ADVANCE, getattr(glyph, "xMin", 0)) for name, glyph in components.items()
    }
    for index, row in enumerate(native.bitmap_parts):
        for value, name in row.items():
            glyph = outlines.bitmap(index, value)
            if value:
                glyph.recalcBounds(glyphs)
            glyphs[name] = glyph
            metrics[name] = (assembler.glyphs[name][1], getattr(glyph, "xMin", 0))
    inks = video.terminal.inks
    ink_names = set(inks.values())
    for name, (text, width, x, y) in assembler.glyphs.items():
        if name in glyphs or name in ink_names:
            continue
        if name == "missingGlyph":
            # Use the .notdef outline at a nonzero GID to avoid font fallback.
            glyphs[name] = glyphs[".notdef"]
            metrics[name] = metrics[".notdef"]
            continue
        if name in video.outlines:
            glyph = video.outlines[name]
            glyph.recalcBounds(glyphs)
            glyphs[name] = glyph
            metrics[name] = (width, getattr(glyph, "xMin", 0))
            continue
        if name in video.rects or name in video.layers:
            glyphs[name] = video.outline(name)
            metrics[name] = (width, 0)
            continue
        if x or y:
            raise ValueError(f"Unexpected glyph offset for {name}")
        glyph = (
            outlines.notdef()
            if name == ".notdef"
            else outlines.draw(
                text, components, bold=native.input_colors.get(name) == color.Color.COMMAND
            )
        )
        if name == ".notdef" or text.strip():
            glyph.recalcBounds(glyphs)
        glyphs[name] = glyph
        metrics[name] = (width, getattr(glyph, "xMin", 0))
    for source, name in inks.items():
        # Share outlines with the one-line display but never advance the pen.
        glyphs[name] = glyphs[source]
        metrics[name] = (0, metrics[source][1])
    font.setupGlyf(glyphs)
    font.setupHorizontalMetrics(metrics)
    font.setupHorizontalHeader(ascent=1005, descent=-295)


def setup_axes(font: FontBuilder, user_steps: int) -> None:
    axes = [
        ("HIST", history.ALL, history.ALL, "History"),
        ("STEP", user_steps + 1, user_steps + 1, "User steps"),
        ("CURX", 255, 128, "Cursor X"),
        ("CURY", 255, 128, "Cursor Y"),
        ("TIME", TIME_MAX, 0, "Playback time"),
    ]
    font.setupFvar([(tag, 0, default, limit, name) for tag, limit, default, name in axes], [])
    font.setupStat([{"tag": tag, "name": name} for tag, _, _, name in axes])


def setup_names(font: FontBuilder, family: str, ps_name: str) -> None:
    font.setupNameTable(
        {
            "copyright": (
                "Copyright 2026 Xiangdong Zeng; "
                "Copyright 2026 The Geist Project Authors "
                "(https://github.com/vercel/geist-font)"
            ),
            "licenseDescription": "Licensed under the SIL Open Font License, Version 1.1.",
            "licenseInfoURL": "https://openfontlicense.org",
            "familyName": family,
            "styleName": "Regular",
            "uniqueFontIdentifier": f"{family} Regular 0.1.0",
            "fullName": f"{family} Regular",
            "psName": ps_name,
            "version": "Version 0.1.0",
        }
    )
    setup_axes(font, native.USER_STEPS)


def build_font() -> tuple[FontBuilder, Framebuffer]:
    """Assemble the VM and its display once, before adding color tables."""
    # The generator stores its state in the module. Start afresh when the
    # builder is called more than once in the same Python process.
    if native.a.lookups:
        reload(native)
    video = Framebuffer(native)
    native.run(video)
    assembler = native.a
    font = FontBuilder(1000, isTTF=True)
    setup_glyphs(font, video)
    setup_names(font, "OpenType OS", "OpenTypeOS-Regular")
    font.setupGvar(video.games.variations | video.player.variations)
    font.setupOS2(
        sTypoAscender=1005,
        sTypoDescender=-295,
        sTypoLineGap=0,
        usWinAscent=1088,
        usWinDescent=394,
    )
    font.setupPost(isFixedPitch=1)
    font.setupMaxp()
    assembler.install(font.font)
    history.install(font.font, playback_variations(font.font, video.player.selections))
    gpos.install(video, font.font)
    if sum(len(lookup.SubTable) for lookup in assembler.lookups) >= 16384:
        raise ValueError("GSUB exceeds the HarfBuzz subtable reference limit")
    font.font["head"].fontRevision = 0.1  # type: ignore
    font.font["head"].created = TIMESTAMP  # type: ignore
    font.font["head"].modified = TIMESTAMP
    font.font.recalcTimestamp = False
    return font, video


def save(font: FontBuilder, path: Path, *, woff2: bool) -> None:
    for flavor in (None, "woff2") if woff2 else (None,):
        output = path.with_suffix(".woff2") if flavor else path
        font.font.flavor = flavor
        font.save(output)
        print(f"Built {output}")


def build(*, woff2: bool = True) -> None:
    font, video = build_font()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    copyfile(ROOT / "OFL.txt", OUTPUT.parent / "OFL.txt")
    save(font, OUTPUT, woff2=woff2)

    # A new name table also needs new name records for fvar and STAT.
    setup_names(font, "OpenType OS Color", "OpenTypeOSColor-Regular")
    video.install_color(font)
    save(font, COLOR_OUTPUT, woff2=woff2)
    clips = {
        clip.mode: {"count": clip.count, "fps": clip.fps, "title": clip.title or clip.mode.upper()}
        for clip in CLIPS.values()
    }
    (OUTPUT.parent / "video.js").write_text(
        f"window.videoClips = {json.dumps(clips, ensure_ascii=False)};\n", encoding="utf-8"
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ttf-only", action="store_true", help="skip WOFF2 compression")
    build(woff2=not parser.parse_args().ttf_only)
