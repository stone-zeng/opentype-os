# Display implementation

The display is built from glyph substitutions and positioning lookups. The machine stores terminal output, pixels and pending transfers in the shaping buffer; there is no external graphics API. [`framebuffer.py`](../src/display/framebuffer.py) connects these devices to the machine, and [`build.py`](../src/build.py) installs their outlines and positioning tables in both font variants.

All right-hand graphics modes—the 256 × 256 framebuffer, QR code display, quantum circuit display, enlarged glyph preview, `radar` and `bow` games, and video player—share a single screen slot (`voff` when idle). Switching modes drops the previous mode's payload at a `Framebuffer.service()` boundary before installing the new one. [GPOS](../src/display/gpos.py) installs five `mark` lookups (unpacked pixel rows, packed vertical bars, QR module attachment, terminal cell ink attachment, and inline color bitmap tiles) plus one `calt` lookup that shifts graphics vertically to align with the first prompt in multiline mode.

[`llm.py`](../src/display/llm.py) also hooks into the terminal stream: validated `llm` requests are tagged during execution and expanded into generated replies during render, before terminal layout runs. See [Language model implementation](llm.md).

## Terminal

[`terminal.py`](../src/display/terminal.py) turns the input history and output records into a 48-column, 16-row view when `calt` is enabled. It indexes surviving input and output records from the end of each stream, pairs commands with their replies, and reserves rows for wrapped output and diagnostics. Rows outside the last screenful are clipped. The terminal leaves two columns for the prompt, so a reply wraps after 46 characters. A long QR or quantum circuit command has a separate continuation path because its argument is streamed rather than held in the ordinary command buffer.

The resulting text is not arranged by inserting actual line breaks. Each visible character becomes a zero-advance ink glyph associated with a cell base. A GPOS mark-to-base lookup attaches the ink at the cell's column and row offset; row spacing is 1,300 font units. One width glyph reserves the terminal's horizontal extent. This also lets debugger views reuse the same cell grid. Without `calt`, the compact display remains on one line.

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

## Quantum circuits

At build time, [`quantum.py`](../src/display/quantum.py) starts from the all-zero state and enumerates all 1,080 three-qubit stabilizer states up to global phase. The eight Clifford gate types give 27 distinct operations once their wires are specified. Each operation has one single-substitution table mapping a state ID to its successor.

During execution, the device reads up to ten gates directly from the input FIFO and stages them ahead of the previous screen. Only a complete, valid circuit replaces that screen. At final scanout, GSUB borrows 1,080 glyphs from `transfer11`–`transfer15` to represent the state ID, using just one at a time. After processing a gate, the lookup replaces its glyph with a display glyph, so later replays no longer match the gate.

[`quantum_art.py`](../src/display/quantum_art.py) supplies the 12,800 × 12,800 vector panel. Ten fixed-width columns draw the circuit, with wires across any unused columns. The final state expands into probability bars and relative phase labels without writing to pixel VRAM. See [Quantum circuits](usage.md#quantum-circuits) for syntax and examples.

## QR codes

[`qr/`](../src/display/qr/) implements a fixed version 4-L, mask 0 QR symbol. The shell streams 1–78 printable ASCII characters directly from the input FIFO. Length is checked before the display is replaced, and the terminating delimiter remains available to the shell.

[`encoding.py`](../src/display/qr/encoding.py) packs the payload in byte mode into 80 data bytes and computes 20 Reed–Solomon parity bytes with GSUB lookups. [`format.py`](../src/display/qr/format.py) defines the finite field and fixed module layout. During scanout, each codeword becomes a base with eight anchors; black or white marks are attached at the corresponding module positions. Fixed modules and the quiet zone are drawn separately, with non-overlapping regions so COLR paint order does not obscure data modules.
