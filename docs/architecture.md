# System architecture

OpenType OS is structured as a two-phase system: an offline Python compiler generates self-contained OpenType fonts, and a host text shaper (such as HarfBuzz) executes the compiled tables on each line of text. At runtime there is no Python process, Wasm module, or TrueType hinting VM—all computation, scheduling, language-model inference, and display layout happen inside standard OpenType layout and variation tables.

## Build-time vs. shaping-time

```text
Build time (Python)
  Geist Mono Regular/Bold + ROM (sh, bf) + LLM and OCR weights + video/game assets
    └─► src/build.py
          ├─► NativeMachine  (ISA, ALU, memory, scheduler, ROM, highlight)
          ├─► Framebuffer    (VRAM, blitter, terminal, bitmap/axis, QR, QC, browser, games, video, LLM and OCR hooks)
          ├─► Debugger       (HIST/STEP FeatureVariations, ss01–ss05 views)
          ├─► Assembler      (prune → compact → pack_classes → share_replays)
          └─► PackedLookupList + GDEF + GPOS + fvar/STAT/gvar (+ COLR/CPAL)
                └─► build/opentype-os{,-colr}.{ttf,woff2}

Shaping time (Host text shaper, per input line)
  Input string ("$...") + variation axes (HIST, STEP, CURX, CURY, TIME) + features
    └─► GSUB FeatureVariations (rvrn: HIST/STEP; rclt: TIME)
    └─► GSUB rlig (boot → CPU/device schedule → debug capture → LLM → OCR → render → scanout)
    └─► GSUB ss01–ss05 (optional debugger snapshot view)
    └─► GSUB calt (48×16 terminal grid projection)
    └─► GSUB rclt (video frame selection)
    └─► GPOS mark & calt (2D placement for terminal, VRAM, QR, browser, inline bitmaps)
    └─► gvar + glyf (+ COLR/CPAL) (outlines, colors and motion in games, video controls and the 404 page)
```

Both font variants share the exact same virtual machine, layout tables, and variation axes. [`build.py`](../src/build.py) builds the shared font once, saves monochrome `build/opentype-os.ttf`, attaches `COLR`/`CPAL` tables to save `build/opentype-os-colr.ttf`, and compresses both to WOFF2.

## Package organization

| Module                              | Responsibility                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                       | Detailed docs            |
| ----------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------ |
| [`src/build.py`](../src/build.py)   | Orchestrates VM assembly, outline loading, `fvar`/`STAT`/`gvar`/`GPOS`/`COLR`/`CPAL` installation, and WOFF2 compression.                                                                                                                                                                                                                                                                                                                                                                                                            | [Font](font.md)          |
| [`src/font/`](../src/font/)         | GSUB [`Assembler`](../src/font/ot.py), Offset16 [`PackedLookupList`](../src/font/packing.py) and capacity inspector, Geist Mono and bitmap [`outlines.py`](../src/font/outlines.py), and [`color.py`](../src/font/color.py) (`COLR` v0/v1 + `CPAL`).                                                                                                                                                                                                                                                                                 | [Font](font.md)          |
| [`src/machine/`](../src/machine/)   | Shared [`isa.py`](../src/machine/isa.py), two-process [`native/`](../src/machine/native/) GSUB CPU (`core`, `alu`, `memory`, `exec`), resident [`shell/`](../src/machine/shell/) and [`brainfuck.py`](../src/machine/brainfuck.py) ROMs, and [`highlight.py`](../src/machine/highlight.py).                                                                                                                                                                                                                                          | [Machine](machine.md)    |
| [`src/display/`](../src/display/)   | [`Framebuffer`](../src/display/framebuffer.py) device controller, [`blitter.py`](../src/display/blitter.py), 48×16 [`terminal.py`](../src/display/terminal.py), [`gpos.py`](../src/display/gpos.py), [`bitmap/`](../src/display/bitmap/) glyph editor & session axis, [`qr/`](../src/display/qr/), [`browser/`](../src/display/browser/), [`quantum.py`](../src/display/quantum.py), [`games/`](../src/display/games/), [`video/`](../src/display/video/), [`llm.py`](../src/display/llm.py), and [`ocr.py`](../src/display/ocr.py). | [Display](display.md)    |
| [`src/llm/`](../src/llm/)           | Integer [`model.py`](../src/llm/model.py) reference (`BigramEncoder` + `BilinearSubwordDecoder`), pure-GSUB compilers in [`gsub/`](../src/llm/gsub/), and trainer [`train.py`](../src/llm/train.py) (dataset generator in [`scripts/build_dataset.py`](../scripts/build_dataset.py)).                                                                                                                                                                                                                                                | [Language model](llm.md) |
| [`src/ocr/`](../src/ocr/)           | [`train.py`](../src/ocr/train.py) fits the integer [`model.py`](../src/ocr/model.py) classifier offline. [`gsub.py`](../src/ocr/gsub.py) compiles the frozen weights into a shared sum and pairwise maximum for ten digits.                                                                                                                                                                                                                                                                                                          | [Display](display.md)    |
| [`src/debugger/`](../src/debugger/) | `HIST`/`STEP` replay control ([`history.py`](../src/debugger/history.py)) and `ss01`–`ss05` state snapshot views ([`views.py`](../src/debugger/views.py), [`disk.py`](../src/debugger/disk.py), [`disasm.py`](../src/debugger/disasm.py)).                                                                                                                                                                                                                                                                                           | [Debugger](debugger.md)  |

## Shaping-time pipeline and feature order

OpenType applies GSUB before GPOS. At shaping time, the engine evaluates `FeatureVariations` from the variation-axis coordinates and selects lookup lists for the relevant features. The table below groups features by role; it does not show execution order:

| Table | Feature       | Role                                                                                                                                                                                                                                                               |
| ----- | ------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| GSUB  | `rvrn`        | Empty by default; `FeatureVariations` binds `HIST` and `STEP` axis ranges to single-substitution markers on `$` and `;`.                                                                                                                                           |
| GSUB  | `rlig`        | Core machine program: input prefix slicing, boot allocation, two-process CPU/device schedule, debugger state capture markers, `llm` and `ocr` inference, output rendering, syntax highlighting, and display scanout.                                               |
| GSUB  | `ss01`–`ss05` | Optional debugger snapshot views (registers, RAM, disk, disassembly, processes/IPC). First enabled view claims the screen and suppresses the normal terminal.                                                                                                      |
| GSUB  | `calt`        | Projects the surviving command history and replies onto a 32 × 24 grid of cell bases and zero-advance ink marks (wrapping `bye;` input at 32 columns). Disabled for the compact single-line view.                                                                  |
| GSUB  | `ss11`–`ss13` | Optional responsive layout overrides: `ss11` switches cell bases to `tty.vcell.*` when active graphics follow `tty.width` (auto-collapsing when off); `ss12` clips streams to the last 16 rows; `ss13` wraps at 48 columns and widens `tty.width`/`video.tail.32`. |
| GSUB  | `rclt`        | Video playback frame selection; `FeatureVariations` on `TIME` selects a two-level radix group and frame glyph per video mode.                                                                                                                                      |
| GPOS  | `calt`        | Shifts graphics layers vertically to align with the top prompt in multiline mode.                                                                                                                                                                                  |
| GPOS  | `ss11`        | Centers active graphics horizontally above the active terminal width (`PairPos` with `IgnoreMarks`) and pads `video.tail.32`/`video.tail.48` to match the terminal advance.                                                                                        |
| GPOS  | `mark`        | Positions unpacked framebuffer pixels and bars, QR code modules, browser text and controls, terminal ink marks on cell bases (`tty.cell.*` / `tty.vcell.*`), and inline color bitmap tiles.                                                                        |

Role and execution order are separate things: OpenType applies rules by lookup index, not by feature tag. In the current build, `rlig` lookups appear before, between, and after `ss01`–`ss05`, `calt`, and `rclt`; the final `rlig` lookup runs after `rclt` as cleanup. To know when a rule runs, inspect the lookup indices in the built font.

From the builder's point of view, `NativeMachine.run()` organizes the rules into six stages:

1. **History & boot** (`boot()`): Recognizes a leading `$`, applies `HIST`/`STEP` selection (disabled if a complete `bye;` appears), expands `$` into the initial machine frame, appends disk/IPC/device storage after the input run, and converts ASCII input glyphs into FIFO tokens (command terminators become NUL and supported HTML entity semicolons stay printable).
2. **Execution schedule** (`schedule()`): Runs 32 service rounds totaling 512 quanta × 32 instructions = 16,384 scheduled steps. Each round interleaves CPU execution (`wakeable`) with `Framebuffer.service()`, which retires pending graphics, QR, browser, quantum circuit, glyph-editor, game, and video requests between CPU passes.
3. **Debugger hooks** (`debugger.install()`): Removes step-budget markers and installs capture gates for `ss01`–`ss05` before the terminal consumes state.
4. **Render and model inference** (`render()`): Handles `bye` power-off clearing, indexes recent input/output records, replaces `llmRequest` spans through `LanguageModel.scanout()` (full GSUB encoder + decoder inference), reduces each validated bitmap to one numeric glyph through `DigitReader.scanout()`, expands browser status tokens, maps state/output glyphs to drawable glyphs, decodes inline 8×8 monochrome bitmaps, applies input syntax coloring (`highlight_input`), and expands inline color/variable bitmaps (`ColorGlyphs.scanout()`).
5. **Display scanout** (`video.scanout()`): Finalizes QR Reed–Solomon encoding and module scanout, simulates the selected quantum circuit and renders its probabilities and phases, then handles glyph previews, game boards, video frame markers, browser pages and HTML layout, and framebuffer columns/bars/pixels.
6. **Output features and positioning**: `ss01`–`ss05`, terminal `calt`/`ss11`–`ss13`, video `rclt`, and GPOS `mark`/`calt`/`ss11` each process the glyphs and state left by earlier stages to produce the final screen.

## Shaping-buffer memory layout

All mutable state exists as a single linear sequence of glyphs in the shaping buffer. Internal state glyphs are classified as GDEF marks (`GlyphClassDef = 3`), and almost every lookup carries a `MarkGlyphSetsDef` filter so it sees only the specific fields it operates on while skipping everything else in O(1) rule context.

After `boot()` completes, the shaping buffer has the following logical regions from left to right:

```text
[ overrun ]
[ PC_A | sleep | regs_A (f, a, b, xhi, xlo, y, z, j, k, r, t, q, s, h, i, l,
         ret, code, length, edited, free, fuel, blocked, ir, im, high, aux0..3) ]
[ RAM_A (40 bytes) | draft_A (pen, n0..15, h0..15, p0..5, colored) ]
[ otherPC (PC_B) | allocChild → parked regs_B (lazily expanded on spawn) | axisLevel ]
[ stepBudget | ROM patch overlay (2 slots) | lit ("$") ]
[ input FIFO (key_*, used_*) ]
[ outmark | terminal output buffer (32 blank + 6×32 lazy pages + limit = 224 cells) ]
[ disk banks 1..31 (byte 0 + lazy 15-byte headers) | 256-byte shared pool (8×32 lazy pages) | disk_end×3 ]
[ shared word (m,n,o,p) | mailbox (u,v,w,g,full) | RAM_B (40 bytes) ]
[ dma.scratch | screen slot (voff / vmargin+VRAM / QR / QC / browser / preview / game / video) ]
```

Key architectural consequences of this layout:

- **Lazy expansion**: Process B's parked registers, terminal output pages beyond the first 32 cells, disk bank headers beyond byte 0, shared disk pool pages, and VRAM columns/bars all start as compact placeholder glyphs and expand via `MultipleSubst` only on first use. This keeps short sessions fast and well inside shaper buffer limits.
- **Multiplexed right-hand screen**: The framebuffer, QR display, quantum simulator, offline browser, enlarged glyph preview, radar/archery games, and video player share a single terminal-adjacent screen slot. Activating a new display mode drops the old payload at a `video.service()` boundary before emitting the new one.
- **Non-contiguous logical arrays**: Each writable disk bank uses distinct glyph names (`disk1_*` .. `disk31_*`) so a mark filter presents any bank's 16-byte header followed by its allocated payload cells in logical order, even when payload cells are scattered across the shared 256-byte pool.

## Variation axes

Both font variants expose five `fvar`/`STAT` axes, split across two OpenType mechanisms:

| Axis   | Range (default) | Mechanism                                  | Purpose                                                                                                            |
| ------ | --------------- | ------------------------------------------ | ------------------------------------------------------------------------------------------------------------------ |
| `HIST` | 0–33 (33)       | GSUB `FeatureVariations` (`rvrn`)          | Truncates input after the _n_-th command terminator before boot (`33` = full line).                                |
| `STEP` | 0–65 (65)       | GSUB `FeatureVariations` (`rvrn`)          | Pauses after _n_ user bytecode fetches (`65` = unrestricted).                                                      |
| `TIME` | 0–1000 (0)      | GSUB `FeatureVariations` (`rclt`) + `gvar` | Selects video frames (`rclt`). Moves the progress bar during playback and the scenery on the 404 page (`gvar`).    |
| `CURX` | 0–255 (128)     | `gvar`                                     | Controls horizontal cursor/range in `radar` and `bow` games.                                                       |
| `CURY` | 0–255 (128)     | `gvar`                                     | Sets the vertical position of the radar cursor, the height of the arrow’s arc and the jump height on the 404 page. |

## Engineering constraints and resource sharing

The compiler shares glyphs and lookup records to fit the machine and its devices within OpenType and HarfBuzz limits.

- **65,535 glyph limit & `post` v2 name limit**: The font contains 59,711 glyphs. Subsystems share temporary fields at different stages. `NativeMachine.shared_scratch_lanes()` provides 16 × 256 byte lanes shared by CPU arithmetic, the compiler, blitter snapshots, digit recognition, QR encoding, quantum simulation, browser routing and HTML layout. Framebuffer row addressing reuses `ram_bus`. The debugger reuses the terminal's cell grid extended to 48 × 16 columns.
- **16-bit GSUB offsets**: OpenType `LookupList` and `Lookup` tables use 16-bit offsets. [`Assembler`](../src/font/ot.py) compacts compatible nested substitutions and converts Format 3 contextual rules into Format 2 class-based subtables. [`PackedLookupList`](../src/font/packing.py) shares identical records and 8-byte extension headers. Each header fits within 65,535 bytes of its owners and addresses a shared body via a 32-bit offset.
- **HarfBuzz 16,384 subtable-reference limit**: Replaying lookups increases referenced subtables even when bytes are shared. `_share_replays()` wraps repeated multi-subtable lookups in a single-subtable dispatcher so the build stays below 16,384 referenced subtables.
- **ROM capacity**: Resident `sh` and `bf` images share 2,991 bytes of usable ROM (with [`isa.py`](../src/machine/isa.py) packing frequent shell branches into 1-byte vectors and 2-byte indexed jumps).

Run `uv run python -m src.font.packing` to inspect live glyph, ROM, lookup, subtable-reference, and Offset16 headroom for a built font.

## Technical specifications

Measurements below reflect the full build (including the embedded language model and both video clips); font size and glyph counts vary if video clips are omitted at build time.

| Subsystem           | Metric                                        | Current value                             | Limit / notes                                                                                                                                                     |
| ------------------- | --------------------------------------------- | ----------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Font artifacts**  | Monochrome TTF / WOFF2                        | 31.9 MiB / 4.08 MiB                       | `build/opentype-os.{ttf,woff2}` (Brotli quality 6)                                                                                                                |
|                     | Color TTF / WOFF2                             | 32.1 MiB / 4.14 MiB                       | `build/opentype-os-colr.{ttf,woff2}` (+ `COLR`/`CPAL`)                                                                                                            |
|                     | Glyph count                                   | 59,711                                    | 65,535 max (5,824 remaining; 5,571 `post` v2 name slots left)                                                                                                     |
|                     | `GSUB` table size                             | 8.16 MiB                                  | 9,710 lookup indices sharing 3,842 physical records                                                                                                               |
|                     | `GSUB` referenced subtables                   | 15,469                                    | < 16,384 (HarfBuzz limit)                                                                                                                                         |
|                     | `GSUB` `LookupList` head / max `Offset16`     | 62,516 B / 60,922 B                       | 65,534 B / 65,535 B                                                                                                                                               |
|                     | `GSUB` `FeatureVariations`                    | 4,511 records                             | Drives `rvrn` (`HIST`, `STEP`) and `rclt` (`TIME`)                                                                                                                |
|                     | `GDEF` / `GPOS`                               | 1,362 `MarkGlyphSets` / 262 lookups       | `GPOS`: 38.9 KiB (6 `mark` + 1 `calt` top-level lookups)                                                                                                          |
|                     | `glyf` / `gvar` / `COLR`                      | 5.81 MiB / 16.5 MiB / 185 KiB             | `COLR` v0/v1 + 2 `CPAL` palettes in color variant                                                                                                                 |
|                     | Variation axes (`fvar` / `STAT`)              | 5 axes                                    | `HIST` (0–33), `STEP` (0–65), `CURX`/`CURY` (0–255), `TIME` (0–1000)                                                                                              |
| **Virtual machine** | Word width & registers                        | 32-bit wrapping (`azjk`)                  | Private word (`rhil`), auxiliary word (`aux0`–`aux3`), 16 × 256 shared scratch lanes                                                                              |
|                     | Processes & RAM                               | 2 contexts × 40 B RAM                     | Private registers and 8 × 8 glyph draft per process                                                                                                               |
|                     | IPC                                           | 32-bit shared word + 32-bit mailbox       | Blocking single-message mailbox (`!` send / `?` receive)                                                                                                          |
|                     | Execution schedule                            | 16,384 scheduled steps / line             | 32 rounds (16 × 3 + 16 × 29 = 512 quanta × 32 instructions)                                                                                                       |
|                     | Writable bytecode budget                      | 64 fetch attempts / process               | Includes blocked retries; ROM fetches uncharged                                                                                                                   |
|                     | Resident ROM                                  | 2,905 B used / 2,991 B usable             | `sh` 2,641 B + `bf` 263 B + 1 B separator (86 B left); 2-slot runtime patch overlay                                                                               |
|                     | Virtual disk                                  | 31 writable banks + 256 B pool            | 16 B header + ≤ 31 B payload per file; 1-level subdirectories                                                                                                     |
| **Display & media** | Terminal (`calt`)                             | 32 cols × 24 rows                         | 1,300-unit leading, 224-cell output buffer, ≤ 39-char command (81 for `qr`, 72 for `qc`, 103 for `chrome`), up to 4 wrapped input lines, up to 24 recent commands |
|                     | Framebuffer & blitter                         | 256 × 256, 8-bit RGB332                   | 256 colors (luma threshold in mono), 16 × 16 overlapping blitter, 8 × 8 bitmap DMA                                                                                |
|                     | Glyph editor                                  | 8 × 8 draft, 1 session axis               | 16 B mono / 29 B 3-color or two-master; signed 24-bit axis; `liga`, `salt`, `map`/`chr`                                                                           |
|                     | Digit recognition (`ocr`)                     | 16 × 16 × 10 `int8` weights and 10 biases | 1,648 / 1,797 correct (91.71%) on UCI Optdigits test images binarized at 8                                                                                        |
|                     | QR code                                       | Version 4-L, mask 0                       | 1–78 printable ASCII chars; 80 data + 20 Reed–Solomon parity bytes in GSUB                                                                                        |
|                     | [Offline browser](display.md#offline-browser) | 9 sites, 3 system pages, 7 status codes   | 96-byte target, 31-byte local files, 30 address characters and a 32 × 10 HTML grid                                                                                |
|                     | Quantum circuits                              | 3 qubits, 1–10 gates                      | 1,080 stabilizer states (up to global phase); 8 Clifford gate types and 27 placement-specific operations; exact probabilities and relative phases                 |
|                     | Video & games                                 | 128 × 96 @ 10 fps / 2 `gvar` games        | Pixel + vector clips (`TIME` + `rclt`); `radar` (64 seeds) & `bow` (65,536 seeds)                                                                                 |
| **Language model**  | Encoder (`BigramEncoder`)                     | 49 classes, 777 bigrams, 20 bits          | 1–35 ASCII prompt, `int8` weights in `[-3, 3]`, saturated `[-32, 31]` scan                                                                                        |
|                     | Decoder (`BilinearSubwordDecoder`)            | 160 BPE tokens, 9 heads, `key_dim = 4`    | ≤ 16 steps, ≤ 16-char reply, 0 readout conflicts, 4,338 `llm*` glyphs                                                                                             |
| **Debugger**        | Replay & inspection                           | 2 axes + 5 stylistic sets                 | `HIST` (0–32), `STEP` (0–64), views `ss01`–`ss05`                                                                                                                 |

## Testing and verification

The test suite under [`tests/`](../tests/) mirrors the source layout and loads the compiled fonts from `build/` through HarfBuzz (`uharfbuzz`, via shared helpers in [`tests/support/`](../tests/support/)), verifying emitted OpenType tables end to end rather than testing Python logic in isolation:

| Suite                                   | Coverage                                                                                                                                                                                           |
| --------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| [`tests/font/`](../tests/font/)         | GSUB assembly, capacity and offset regression limits, monochrome/color parity, `COLR`/`CPAL`, and WOFF2 compression.                                                                               |
| [`tests/machine/`](../tests/machine/)   | ISA/ROM linking, native instructions, registers, process scheduling and IPC, virtual filesystem, Brainfuck, and input syntax highlighting.                                                         |
| [`tests/display/`](../tests/display/)   | 32 × 24 terminal layout, framebuffer/blitter/DMA, bitmap/color/two-master glyph editing and session axis, browser routing, HTML and replay, QR codes, quantum circuits, games, and video playback. |
| [`tests/llm/`](../tests/llm/)           | Bit-exact agreement between [`model.py`](../src/llm/model.py) and GSUB inference in HarfBuzz, base-32 arithmetic edge cases, dataset/trainer invariants, and `$llm` terminal integration.          |
| [`tests/ocr/`](../tests/ocr/)           | HarfBuzz and NumPy agreement across all 17 axis levels, ties, editor commands, replay and output colors.                                                                                           |
| [`tests/debugger/`](../tests/debugger/) | `HIST`/`STEP` replay control, disassembly, disk snapshots, and `ss01`–`ss05` views.                                                                                                                |

Rebuild the fonts after changing any generator code (pass `--ttf-only` when testing only the TTF files):

```sh
uv run ruff format --check .
uv run ruff check .
uv run python -m src.build
uv run python -m pytest
```
