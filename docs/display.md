# Display implementation

The display is built from glyph substitutions and positioning lookups. The machine stores terminal output, pixels and pending transfers in the shaping buffer; there is no external graphics API. [`src/display/framebuffer.py`](../src/display/framebuffer.py) connects these devices to the machine, and [`src/build.py`](../src/build.py) installs their outlines and positioning tables in both font variants.

## Terminal

[`src/display/terminal.py`](../src/display/terminal.py) turns the input history and output records into a 48-column, 16-row view when `calt` is enabled. It indexes surviving input and output records from the end of each stream, pairs commands with their replies, and reserves rows for wrapped output and diagnostics. Rows outside the last screenful are clipped. The terminal leaves two columns for the prompt, so a reply wraps after 46 characters. A long QR command has a separate continuation path because its argument is streamed rather than held in the ordinary command buffer.

The resulting text is not arranged by inserting actual line breaks. Each visible character becomes a zero-advance ink glyph associated with a cell base. A GPOS mark-to-base lookup attaches the ink at the cell's column and row offset; row spacing is 1,300 font units. One width glyph reserves the terminal's horizontal extent. This also lets debugger views reuse the same cell grid. Without `calt`, the compact display remains on one line.

## Framebuffer and transfers

The framebuffer is 256 × 256 pixels in RGB332. Both fonts keep the same color indices in their state. The color font maps them to COLR layers; the monochrome font uses a brightness threshold to choose foreground ink or an empty outline.

Storing every pixel separately would make even a blank screen expensive. VRAM therefore starts as groups of 16 columns. A cold column represents 16 uniform vertical bars, each 16 pixels high. A write opens only the columns and bars it needs; a nonuniform bar expands into individual pixel glyphs. Full-screen clears replace the screen with a compact representation. Rectangle fills keep unaffected portions packed where possible and expand partial boundary bars.

The CPU dispatches display instructions through a shared service. An I/O wait preserves the caller's state while a transfer is completed between scheduler passes. Bulk updates are flushed before another process can touch VRAM. `src/display/blitter.py` validates the source and destination rectangles, opens the affected columns and copies from a snapshot so overlapping rectangles work. Transfers are limited to 16 × 16 pixels. Bitmap DMA in `dma.py` validates and transfers 8 × 8 hexadecimal bitmaps, transposes rows into columns, and uses the same column-opening machinery for drawing.

At scanout, each column advances by one pixel pitch. GPOS positions packed bars and expanded pixels vertically. A separate margin puts the graphics area beside the terminal. The state representation, drawing commands and positioning are shared by the monochrome and color outputs; only the outlines and color layers differ.

## Glyph editor and typesetting

`src/display/editor.py` implements an 8 × 8 draft for each process. The draft is allocated on first use immediately before that process's RAM. A monochrome draft holds 16 nibbles. A second plane and palette fields are allocated when needed for color or two-master editing. Transformations operate on the draft's registers, including flips, shifts and individual pixel or row edits.

The on-disk monochrome form is 16 hexadecimal characters. `paint_codec.py` encodes a color or two-master draft in 29 bytes: a marker, six palette or mode characters, and two packed planes using a 64-character alphabet. `paint_dma.py` handles transfers between this representation, RAM and display output. Validation occurs before the encoded data is used; ordinary text files can therefore fall back to normal typesetting.

`codepoints.py` parses Unicode scalars and formats filenames with a `U+` prefix and four to six uppercase hex digits. The shell uses the same formatter to write a mapping with `map` and to compare filenames with `chr`. A matching one-byte file names a glyph in the current directory. The shell reads that glyph through the same bitmap transfer as `type`, bypassing `liga` and `salt`. The font's `cmap` stays fixed, so `ord` continues to report the original ASCII input.

The single guest-defined axis is session state maintained by `axis.py`, separate from the font's `HIST` and `STEP` debugging axes. For two-master glyphs, `paint.py` decodes the planes and uses the selected interpolation level to choose pixel outlines. Partial pixels can grow from a shared neighboring edge; isolated changing pixels grow from their centers. The chosen level is captured with output, so changing the session axis does not alter earlier output. The same data can be drawn inline or as a large preview.

## Treasure radar

[`src/display/radar.py`](../src/display/radar.py) draws the radar as glyph outlines. The shell mixes the decimal seed with guest bytecode, and the display uses the low six bits to select the corresponding layers. The [`gvar` data](../src/display/radar_ink.py) moves the crosshair with `CURX` and `CURY`. Each distance threshold the crosshair crosses on its way to the treasure adds one fifth to the signal bar. The color font draws the gradient with shared COLR v0 layers and covers the unfilled portion with a variable track. On a hit, the crosshair, rings and grid collapse to points as the [chest and fireworks](../src/display/fireworks.py) expand. Moving away restores the radar.

## Archery

[`src/display/archery.py`](../src/display/archery.py) derives the range and height separately. The shell computes `79s(10s + 3)` for seed `s`. The display XORs the two nibbles of each of the low two bytes to obtain a pair of four-bit indices. The target coordinates are `CURX` 15–240 and `CURY` 10–235, both in steps of 15. The 16 × 16 layouts repeat over a period of 65,536 seeds. Each layout places a ring at the apex of a winning shot and a bullseye at its endpoint. The [pixel art](../src/display/archery_art.py) shares a 128 × 128 grid. The ring and bullseye stay fixed as the two axes change. A two-axis `gvar` region reveals the hit lettering and sparks when both coordinates are within tolerance.

The [trajectory](../src/display/archery_trail.py) follows a quadratic curve. Relative to the bow, its centerline starts at (0, 0), has control point (R/2, 2H) and ends at (R, 0), where R is the range and H is the apex height. Both vary linearly with their respective axes. The trajectory is a fine dashed line, with a color gradient in the color font and an arrowhead joined to its final dash. The color font paints the entire board in a single COLR v0 glyph, with the trajectory between the back and front of the ring.

At build time, the font samples the arc at the horizontal position of the ring. For each integer `CURX`, it derives the `CURY` intervals that touch either rim, rounding the height adjustment to the pixel grid. Inside those intervals, `gvar` collapses each dash beyond the ring to a point, including the arrowhead. Shots through the opening or clear of the ring keep the full trajectory.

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
