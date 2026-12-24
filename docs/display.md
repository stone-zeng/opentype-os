# Display implementation

The display is built from glyph substitutions and positioning lookups. The machine stores terminal output, pixels and pending transfers in the shaping buffer; there is no external graphics API. [`src/display/framebuffer.py`](../src/display/framebuffer.py) connects these devices to the machine, and [`src/build.py`](../src/build.py) installs their outlines and positioning tables in both font variants.

## Terminal

[`src/display/terminal.py`](../src/display/terminal.py) turns the input history and output records into a 48-column, 16-row view when `calt` is enabled. It indexes surviving input and output records from the end of each stream, pairs commands with their replies, and reserves rows for wrapped output and diagnostics. Rows outside the last screenful are clipped. The terminal leaves two columns for the prompt, so a reply wraps after 46 characters. A long QR command has a separate continuation path because its argument is streamed rather than held in the ordinary command buffer.

The resulting text is not arranged by inserting actual line breaks. Each visible character becomes a zero-advance ink glyph associated with a cell base. A GPOS mark-to-base lookup attaches the ink at the cell's column and row offset; row spacing is 1,300 font units. One width glyph reserves the terminal's horizontal extent. This also lets debugger views reuse the same cell grid. Without `calt`, the compact display remains on one line.

## Framebuffer and transfers

The framebuffer is 256 × 256 pixels in RGB332. Both fonts keep the same color indices in their state. The color font maps them to COLR layers; the monochrome font uses a brightness threshold to choose foreground ink or an empty outline.

Storing every pixel separately would make even a blank screen expensive. VRAM therefore starts as groups of 16 columns. A cold column represents 16 uniform vertical bars, each 16 pixels high. A write opens only the columns and bars it needs; a nonuniform bar expands into individual pixel glyphs. Full-screen clears replace the screen with a compact representation. Rectangle fills keep unaffected portions packed where possible and expand partial boundary bars.

Display transfers finish before another process can access VRAM. The [blitter](../src/display/blitter.py) snapshots up to 16 × 16 pixels so overlapping copies work. Bitmap DMA transposes 8 × 8 bitmaps into columns.

At scanout, each column advances one pixel and [GPOS](../src/display/gpos.py) positions bars and individual pixels vertically.

## Glyph editor and typesetting

The [bitmap editor](../src/display/bitmap/) gives each process an 8 × 8 draft. Monochrome glyphs occupy 16 hexadecimal characters on disk. Color and two-master glyphs use 29 bytes for the header and two packed planes.

For two-master glyphs, the session axis selects the pixel outlines at output time. Changing pixels grow from a shared edge or, if isolated, from the center. Later axis changes leave earlier output intact.

`map` and `chr` use files named `U+` followed by four to six uppercase hexadecimal digits. Each file names a glyph in the current directory. `chr` bypasses `liga` and `salt`. The font's `cmap` stays fixed.

## Treasure radar

The [radar](../src/display/games/radar.py) uses the low six bits of the mixed seed to select a target. As the crosshair approaches it, `gvar` fills the signal bar in five steps. On a hit, the grid and rings collapse to points as the chest and fireworks expand.

## Archery

[Archery](../src/display/games/bow.py) derives the target distance and ring height from the seed. The [quadratic Bézier trajectory](../src/display/games/trail.py) passes between the front and back layers of the ring. When it touches the rim, `gvar` collapses the dashes beyond the ring and the arrowhead to points.

## Video players

The guest checks the full argument of `play pixel` or `play vector` before passing `p` or `v` in register A to the `\h` display instruction. Each player occupies the same screen as the games. It draws a 128 × 96 image between two control bars, using a composite glyph in monochrome and ordered COLR layers in color.

[`Clip`](../src/display/video/__init__.py) supplies frames by index at build time. `Clip.pixels` accepts rows of palette indices. The [encoder](../src/display/video/codec.py) merges matching runs on adjacent rows into rectangles. Vector frames supply closed contours grouped by palette key, starting with a point and continuing with line endpoints or quadratic control and endpoint pairs. Missing contours collapse to a point so the number and types of points stay constant across frames.

The host advances `TIME` from 0 to 1000. The encoder gives each frame a range of axis values and uses complementary `gvar` deltas to hold its shape across that range. The endpoint selects the final frame. The current calibration cards stay still while the frame counter and progress bar advance.

For future VM recordings, `time_windows` can also group a sequence of `(HIST, STEP)` checkpoints from the same command line. Playing such a recording would require selecting a checkpoint before the VM runs. The current player changes outlines only. The shell cannot yet create, store or replay user recordings.

## QR codes

`src/display/qr/` implements a fixed version 4-L, mask 0 QR symbol. The shell streams 1–78 printable ASCII characters directly from the input FIFO. Length is checked before the display is replaced, and the terminating delimiter remains available to the shell.

`encoding.py` packs the payload in byte mode into 80 data bytes and computes 20 Reed–Solomon parity bytes with GSUB lookups. `format.py` defines the finite field and fixed module layout. During scanout, each codeword becomes a base with eight anchors; black or white marks are attached at the corresponding module positions. Fixed modules and the quiet zone are drawn separately, with non-overlapping regions so COLR paint order does not obscure data modules.

## Tests

The display tests in `tests/display/` exercise terminal layout, framebuffer operations, bitmap and color editing, interpolation, typesetting and QR output. They shape text using the generated fonts, so they test the emitted OpenType behavior as well as the Python-side helpers.
