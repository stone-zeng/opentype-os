"""Build the OpenType OS font and its native GSUB machine."""

import argparse
import tomllib
from collections.abc import Generator
from concurrent.futures import ProcessPoolExecutor
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from shutil import copyfile
from time import perf_counter, time
from unittest.mock import patch

from fontTools.fontBuilder import FontBuilder
from fontTools.misc.timeTools import timestampSinceEpoch
from fontTools.ttLib import woff2
from fontTools.ttLib.standardGlyphOrder import standardGlyphOrder
from fontTools.ttLib.tables._g_l_y_f import Glyph

from src import ROOT
from src.debugger import history
from src.display import gpos
from src.display.framebuffer import Framebuffer
from src.display.video.codec import TIME_MAX, playback_variations
from src.font import color, outlines
from src.machine.native import NativeMachine

OUTPUT = ROOT / "build" / "opentype-os.ttf"
COLOR_OUTPUT = OUTPUT.with_name("opentype-os-colr.ttf")
DEFAULT_WOFF2_QUALITY = 6
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def setup_glyphs(font: FontBuilder, cpu: NativeMachine, video: Framebuffer) -> None:
    """Install the shared text, bitmap, display, and zero-advance terminal glyphs."""
    components = outlines.load()
    command_chars = "".join(
        text
        for name, (text, _, _, _) in cpu.a.glyphs.items()
        if cpu.input_colors.get(name) == color.Color.COMMAND
    )
    components.update(outlines.load(outlines.BOLD_SOURCE, bold=True, chars=command_chars))
    for name in components:
        cpu.a.glyph(name, width=outlines.ADVANCE, internal=False)
    # post 2.0 reserves the first 258 name indices, even for unused names.
    names = cpu.a.glyphs.keys() - set(standardGlyphOrder)
    if len(cpu.a.glyphs) > 65535 or len(names) + len(standardGlyphOrder) > 65536:
        raise ValueError("Glyph or post name limit exceeded. Reduce the video frame rate.")
    font.setupGlyphOrder(list(cpu.a.glyphs))
    font.setupCharacterMap({**cpu.cmap, 0x034F: cpu.caret})
    glyphs: dict[str, Glyph] = dict(components)
    metrics: dict[str, tuple[int, int]] = {
        name: (outlines.ADVANCE, getattr(glyph, "xMin", 0)) for name, glyph in components.items()
    }
    for index, row in enumerate(cpu.bitmap_parts):
        for value, name in row.items():
            glyph = outlines.bitmap(index, value)
            if value:
                glyph.recalcBounds(glyphs)
            glyphs[name] = glyph
            metrics[name] = (cpu.a.glyphs[name][1], getattr(glyph, "xMin", 0))
    inks = video.terminal.inks
    ink_names = set(inks.values())
    for name, (text, width, x, y) in cpu.a.glyphs.items():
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
                text, components, bold=cpu.input_colors.get(name) == color.Color.COMMAND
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
    for name in (video.terminal.semi, video.terminal.semi_empty):
        glyphs[name] = glyphs["input_separator"]
        metrics[name] = (0, metrics["input_separator"][1])
    video.setup_palette_layers(glyphs, metrics)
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


def setup_names(
    font: FontBuilder, family: str, ps_name: str, *, user_steps: int | None = None
) -> None:
    font.setupNameTable(
        {
            "copyright": (
                "Copyright 2026, 2027 Xiangdong Zeng; "
                "Copyright 2026 The Geist Project Authors "
                "(https://github.com/vercel/geist-font)"
            ),
            "licenseDescription": "Licensed under the SIL Open Font License, Version 1.1.",
            "licenseInfoURL": "https://openfontlicense.org",
            "familyName": family,
            "styleName": "Regular",
            "uniqueFontIdentifier": f"{family} Regular {VERSION}",
            "fullName": f"{family} Regular",
            "psName": ps_name,
            "version": f"Version {VERSION}",
        }
    )
    if user_steps is None:
        user_steps = NativeMachine.USER_STEPS
    setup_axes(font, user_steps)


def build_font() -> tuple[FontBuilder, Framebuffer]:
    """Assemble the VM and its display once, before adding color tables."""
    cpu = NativeMachine()
    video = Framebuffer(cpu)
    cpu.run(video)
    assembler = cpu.a
    font = FontBuilder(1000, isTTF=True)
    setup_glyphs(font, cpu, video)
    setup_names(font, "OpenType OS", "OpenTypeOS-Regular", user_steps=cpu.USER_STEPS)
    font.setupGvar(video.games.variations | video.player.variations | video.browser.variations)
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
    # The fixed-point head revision holds major.minor; the name table keeps the full version.
    major, minor, *_ = VERSION.split(".")
    timestamp = timestampSinceEpoch(time())
    font.updateHead(fontRevision=float(f"{major}.{minor}"), created=timestamp, modified=timestamp)
    font.font.recalcTimestamp = False
    return font, video


@contextmanager
def timed(label: str) -> Generator[None]:
    start = perf_counter()
    yield
    print(f"{label} in {perf_counter() - start:.2f}s", flush=True)


def compress_woff2(source: Path, *, quality: int) -> None:
    output = source.with_suffix(".woff2")
    # fontTools doesn't expose Brotli quality. Limit the override to this worker process.
    compress = partial(woff2.brotli.compress, quality=quality)
    with (
        timed(f"Built {output} (Brotli {quality})"),
        patch.object(woff2.brotli, "compress", compress),
    ):
        woff2.compress(source, output)


def build(*, woff2: bool = True, woff2_quality: int = DEFAULT_WOFF2_QUALITY) -> None:
    with timed("Assembled shared font data"):
        font, video = build_font()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    copyfile(ROOT / "OFL.txt", OUTPUT.parent / "OFL.txt")
    with timed(f"Built {OUTPUT}"):
        font.save(OUTPUT)
    with timed(f"Built {COLOR_OUTPUT}"):
        # A new name table also needs new name records for fvar and STAT.
        setup_names(font, "OpenType OS Color", "OpenTypeOSColor-Regular")
        video.install_color(font)
        font.save(COLOR_OUTPUT)

    if woff2:
        compress = partial(compress_woff2, quality=woff2_quality)
        with ProcessPoolExecutor(max_workers=2) as pool:
            list(pool.map(compress, (OUTPUT, COLOR_OUTPUT)))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ttf-only", action="store_true", help="skip WOFF2 compression")
    parser.add_argument(
        "--woff2-quality",
        type=int,
        choices=range(12),
        default=DEFAULT_WOFF2_QUALITY,
        metavar="0-11",
        help="Brotli compression level for WOFF2 (default: %(default)s)",
    )
    args = parser.parse_args()
    with timed("Completed build"):
        build(woff2=not args.ttf_only, woff2_quality=args.woff2_quality)
