# Display implementation

The display is built from glyph substitutions and positioning lookups. The machine stores terminal output, pixels and pending transfers in the shaping buffer; there is no external graphics API. [`framebuffer.py`](../src/display/framebuffer.py) connects these devices to the machine, and [`build.py`](../src/build.py) installs their outlines and positioning tables in both font variants.

The 256 × 256 framebuffer, QR codes, quantum circuits, offline browser, enlarged glyph previews, games and video player share one screen slot on the right (`voff` when idle). At a `Framebuffer.service()` boundary, `video.reset` discards the previous payload on a mode switch. [GPOS](../src/display/gpos.py) installs six top-level `mark` lookups for pixel rows, packed bars, QR modules, browser text, terminal ink and inline color bitmap tiles. A `calt` lookup shifts graphics vertically to align with the first prompt in multiline mode. Three orthogonal `ss11`–`ss13` features stack active graphics above the terminal, clip to 16 rows, or widen to 48 columns.

[`llm.py`](../src/display/llm.py) also hooks into the terminal stream: validated `llm` requests are tagged during execution and expanded into generated replies during render, before terminal layout runs. See [Language model implementation](llm.md).

## Terminal

[`terminal.py`](../src/display/terminal.py) turns the input history and output records into a 32-column, 24-row view when `calt` is enabled. It indexes surviving input and output records from the end of each stream, pairs commands with their replies orthogonally, and reserves rows for wrapped input, wrapped output, and diagnostics. Rows outside the last screenful are clipped. The terminal leaves two columns for the prompt, so commands and replies wrap after 30 characters. Any command can occupy up to four input rows (120 characters). After `bye;`, `calt` wraps the raw typed input at 32 columns without adding prompts or output, while disabling `calt` keeps the original single-line view.

The resulting text is not arranged by inserting actual line breaks. Each visible character becomes a zero-advance ink glyph attached to an invisible cell base (`tty.cell.*`, or `tty.vcell.*` when stacked below active graphics under `ss11`). A GPOS mark-to-base lookup positions every cell at its target row and column, with row spacing of 1,300 font units. One width glyph reserves the terminal's horizontal extent (`tty.width` for 32 columns, `tty.width.48` for 48 columns under `ss13`). Debugger views (`ss01`–`ss05`) reuse the same `tty.cell.*` grid. Without `calt`, the compact display remains on one line.

Three orthogonal responsive layout features can be combined freely when `calt` is active (and remain inert when `calt` is off or in `ss01`–`ss05` debugger views):

- **`ss11` (graphics on top)**: Detects active graphics ahead of `tty.width` in GSUB and switches terminal cell bases 1-to-1 from `tty.cell.*` to `tty.vcell.*` (anchored `-(12800 + 2600) = -15400` units lower, auto-collapsing to `y = 0` on `voff`, `cls;`, or `bye;`), centers the 12,800-unit screen over the active terminal width via GPOS `PairPos` (`IgnoreMarks`), and pads `video.tail.32` (`+3200`) or `video.tail.48` (`+8000`) so the total run advance still matches the terminal width.
- **`ss12` (compact 16 rows)**: Clips both input and output streams to the last 16 rows (`rows[0..15]`) before the default 24-row clip lookup runs.
- **`ss13` (wide 48 columns)**: Numbers and wraps lines at 48 columns (46 payload characters, or 48 raw characters after `bye;`) before the default 32-column lookup runs, and switches `tty.width` to `tty.width.48` and `video.tail.32` to `video.tail.48`.

## Framebuffer and transfers

The framebuffer is 256 × 256 pixels in RGB332. Both fonts keep the same color indices in their state. The color font maps them to COLR layers; the monochrome font uses a brightness threshold to choose foreground ink or an empty outline.

Storing every pixel separately would make even a blank screen expensive. VRAM therefore starts as groups of 16 columns. A cold column represents 16 uniform vertical bars, each 16 pixels high. A write opens only the columns and bars it needs; a nonuniform bar expands into individual pixel glyphs. Full-screen clears replace the screen with a compact representation. Rectangle fills keep unaffected portions packed where possible and expand partial boundary bars.

Display transfers finish before another process can access VRAM. The [blitter](../src/display/blitter.py) snapshots up to 16 × 16 pixels so overlapping copies work. Bitmap DMA transposes 8 × 8 bitmaps into columns.

At scanout, each column advances one pixel and [GPOS](../src/display/gpos.py) positions bars and individual pixels vertically.

## Glyph editor and typesetting

The [bitmap editor](../src/display/bitmap/) gives each process an 8 × 8 draft. Monochrome glyphs occupy 16 hexadecimal characters on disk. Color and two-master glyphs use 29 bytes for the header and two packed planes.

For two-master glyphs, the session axis selects the pixel outlines at output time. Changing pixels grow from a shared edge or, if isolated, from the center. Later axis changes leave earlier output intact.

At the shell's validated `ocr` site, [`ocr.py`](../src/display/ocr.py) snapshots the bitmap and current axis level (0–16) into the terminal output using DMA as one recognition request; only the result occupies an output cell. Only `\O` at the shell's `ocr_request` label triggers recognition; every other `\O` retains its normal Unicode output. [`gsub.py`](../src/ocr/gsub.py) combines the two bit planes of a color bitmap with bitwise OR. For two masters it interpolates their per-digit scores: `(16 − level) × score₁ + level × score₂`. The highest score wins, with ties going to the smaller digit. The multiline and compact terminal views both show just that one digit.

`map` and `chr` use files named `U+` followed by four to six uppercase hexadecimal digits. Each file names a glyph in the current directory. `chr` bypasses `liga` and `salt`. The font's `cmap` stays fixed.

## Treasure radar

The [radar](../src/display/games/radar.py) uses the low six bits of the mixed seed to select a target. As the crosshair approaches it, `gvar` fills the signal bar in five steps. On a hit, the grid and rings collapse to points as the chest and fireworks expand.

## Archery

[Archery](../src/display/games/bow.py) derives the target distance and ring height from the seed. The [quadratic Bézier trajectory](../src/display/games/trail.py) passes between the front and back layers of the ring. When it touches the rim, `gvar` collapses the dashes beyond the ring and the arrowhead to points.

## Video players

The [player](../src/display/video/__init__.py) provides separate `pixel` and `vector` default displays and `bad-apple` and `naiwa` video clips. The source links are listed in [README.md](../assets/README.md). At build time it samples each clip on a 128 × 96 canvas. `Clip.pixels` merges matching runs on adjacent rows into rectangles. Vector frames supply quadratic outlines grouped by color. Identical frames share a glyph, with COLR layers for color.

As the host advances `TIME`, GSUB `FeatureVariations` on `rclt` selects a two-level radix group and then a frame glyph within it (`select_frames()` in [`codec.py`](../src/display/video/codec.py)). Only the progress bar uses `gvar`. Debugger replay takes precedence, so changing `HIST` or `STEP` selects the first frame.

## Offline browser

[`browser/`](../src/display/browser/) takes a `chrome` request from the input FIFO in two batches of up to 48 printable ASCII characters. Each batch fits a single HarfBuzz context. The shell consumes the terminating NUL to open the reply record. For `file://name` and `file:///name`, the [shell](../src/machine/shell/files.py) looks up the case-sensitive name in the current directory and snapshots up to 31 bytes in process RAM. Rewriting or deleting the file leaves the displayed page intact.

[`routes.py`](../src/display/browser/routes.py) preserves the original address and folds a scratch copy to lowercase. One `LigatureSubst` lookup matches ten preset sites, `about:blank`, `about:help`, `about:os` and redirects, trying the longest routes first. The `web.urlEnd` sentinel prevents `google.com.evil` from matching `google.com`. The service stores the index of one of seven HTTP responses in register `T`. The shell emits one token per reply, expanded to colored text before terminal layout. Each reply survives later page changes, and `HIST` replays the same requests in order.

[`sites.py`](../src/display/browser/sites.py) registers each site’s title, paths, page and tab icon. The router and help page read that registry. The page and icon use the same vector drawing code. CPAL stores exact brand colors with optional dark variants. Outline cutouts preserve details in monochrome. Anyway.FM and The Type share hand-drawn strokes for Chinese lettering. The Type groups its background, reversed 字 and text in one ordered COLR stack to keep the small labels visible.

Each `chrome` command replaces the previous page marker with a zero-advance glyph containing its title and icon. The display reset discards the old address and body. At scanout, [`chrome.py`](../src/display/browser/chrome.py) expands only the active page. [`layout.py`](../src/display/browser/layout.py) keeps the last three tabs and positions them from left to right with GPOS. Clearing the display removes the tabs. `HIST` restores earlier pages by replaying the commands.

[`markup.py`](../src/display/browser/markup.py) skips attributes, folds tags and entities into tokens, then propagates headings and inline styles in two passes. [`layout.py`](../src/display/browser/layout.py) wraps at 32 columns and clips after ten rows. One GPOS mark-to-base lookup positions text and controls on 320 zero-advance cells, 30 address anchors and three tab anchors. The 12,800 × 12,800 vector frame leaves the text areas open so COLR painting cannot cover the ink. On a 404 page, `gvar` lifts the dinosaur with `CURY` and moves the cactus, clouds and pebbles with `TIME`. See the [browser examples](usage.md#offline-browser) for sites, status codes and HTML syntax.

## Quantum circuits

At build time, [`quantum.py`](../src/display/quantum.py) starts from the all-zero state and enumerates all 1,080 three-qubit stabilizer states up to global phase. The eight Clifford gate types give 27 distinct operations once their wires are specified. Each operation has one single-substitution table mapping a state ID to its successor.

During execution, the device reads up to ten gates directly from the input FIFO and stages them ahead of the previous screen. Only a complete, valid circuit replaces that screen. At final scanout, GSUB borrows 1,080 glyphs from `transfer11`–`transfer15` to represent the state ID, using just one at a time. After processing a gate, the lookup replaces its glyph with a display glyph, so later replays no longer match the gate.

[`quantum_art.py`](../src/display/quantum_art.py) supplies the 12,800 × 12,800 vector panel. Ten fixed-width columns draw the circuit, with wires across any unused columns. The final state expands into probability bars and relative phase labels without writing to pixel VRAM. See [Quantum circuits](usage.md#quantum-circuits) for syntax and examples.

## QR codes

[`qr/`](../src/display/qr/) implements a fixed version 4-L, mask 0 QR symbol. The shell streams 1–78 printable ASCII characters directly from the input FIFO. Length is checked before the display is replaced, and the terminating delimiter remains available to the shell.

[`encoding.py`](../src/display/qr/encoding.py) packs the payload in byte mode into 80 data bytes and computes 20 Reed–Solomon parity bytes with GSUB lookups. [`format.py`](../src/display/qr/format.py) defines the finite field and fixed module layout. During scanout, each codeword becomes a base with eight anchors; black or white marks are attached at the corresponding module positions. Fixed modules and the quiet zone are drawn separately, with non-overlapping regions so COLR paint order does not obscure data modules.
