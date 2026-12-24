# OpenType OS

[![CI](https://github.com/stone-zeng/opentype-os/actions/workflows/ci.yml/badge.svg)](https://github.com/stone-zeng/opentype-os/actions/workflows/ci.yml)

An OpenType font with an operating system inside.

Inspired by [Slop Sans](https://github.com/context-dot-dev/slopsans) and [Geist Mono Highlight](https://geist-mono-highlight.vercel.app/). Implemented with GPT-6.3 Astra.

## Build

```sh
mkdir -p assets
curl --fail --location --output assets/GeistMono-Regular.ttf https://github.com/vercel/geist-font/raw/refs/heads/main/fonts/GeistMono/ttf/GeistMono-Regular.ttf
curl --fail --location --output assets/GeistMono-Bold.ttf https://github.com/vercel/geist-font/raw/refs/heads/main/fonts/GeistMono/ttf/GeistMono-Bold.ttf
uv run python -m src.build
```

The build produces `build/opentype-os.ttf` (monochrome) and `build/opentype-os-colr.ttf` (color).

## Examples

Apply either font to a text area with wrapping off. Type `$` once to start and `;` to run each command. Keep the input on one line. The font draws `$` for input and `>` for output. The caret and copied text still follow the original line. Each edit replays it from the initial state.

For example, type `$mkdir d;cd d;pwd;` to see

```sh
$ mkdir d
> OK
$ cd d
> OK
$ pwd
> /d
$
```

Leave room for 16 rows at 1.3 em per row. The terminal uses 28.8 em of width, or 42.8 em with graphics. Disable `calt` for the compact single-line view. The table below shows just the results.

| Input | Output |
|---|---|
| `$echo hello;` | `hello` |
| `$ord ABC;` | `U+0041 U+0042 U+0043` |
| `$chr 41 U+0042 43 20 4E2D;` | `ABC □` |
| `$add 3 2;` | `5` |
| `$add 12 34;sub 3 8;mul 7 9;` | `46`<br>`-5`<br>`63` |
| `$write f hi;cat f;` | `OK`<br>`hi` |
| `$mkdir d;cd d;pwd;` | `OK`<br>`OK`<br>`/d` |
| `$write p -OH;run p;` | `OK`<br>`FFFFFFFF` |
| `$write p ++++++++[>++++++++<-]>+.;bf p;` | `OK`<br>`A` |
| `$write f hello;cls;cat f;` | `hello` |
| `$echo hello;bye;echo ignored;` | Only the typed input remains |
| `$vga;` | `OK` and a 256 × 256 test chart |
| `$qr https://github.com/stone-zeng/opentype-os;` | A scannable QR code for the project URL |
| `$vga 127 128 255;vga 127 128;` | `OK`<br>`255` and a white pixel near the center |
| `$fill 0 0 255 255 3;` | A blue screen |
| `$wall 3C42A581A599423C;` | A full-screen smiley |
| `$dma 100 120 0066FFFF7E3C1800;blit 100 120 148 120 8 8;` | Two small hearts |
| `$glyph A 183C66667E666600;glyph B 7C66667C66667C00;type ABBA;` | `ABBA` in your own pixel lettering |
| `$glyph R 001008FC08100000;liga -> R;salt r R;type a->b r \r;` | `a→b → r` with a custom arrow and an escaped `r` |
| `$glyph A 183C66667E666600;show A;` | A full-screen preview of `A` |
| `$new +;row 4 .######.;set 4 3;set 4 5;` | A live preview of the draft |
| `$new A;pal 224 252 28;row 3 .111111.;row 4 .222222.;row 5 .333333.;save;type A\A;show A;` | Red, yellow and green stripes beside an original A, plus a large preview |
| `$glyph A 183C66667E666600;edit A;flip y;save;type A\A;` | An upside-down pixel `A` followed by the original Geist Mono `A` |
| `$axis FLIP 0 100 0;glyph A 183C66667E666600;edit A;master 2;flip y;save;cls;type A;axis FLIP 50;type A;axis FLIP 100;type A;show A;` | The same glyph at three axis values, with the last one enlarged |
| `$axis wght 0 100 50;new X;set 4 4;master 2;row 4 ..###...;set 4 3;set 4 5;save;cls;type X;show X;` | A cross growing from one pixel. Change `50` to adjust the length of its arms. |

## Debug views

Use the `HIST` variation axis to replay the same line without editing it. Set it to `0` to boot, `1`–`32` to run through the corresponding semicolon, or `33` (default) to run the full input. If the selected semicolon is missing, the full input runs.

Try `$new A;row 1 ...##...;row 2 ..#..#..;set 4 5;flip x;save;show A;`. Move `HIST` from `1` to `5` to watch the draft change. Position `6` saves it to disk and `7` displays the saved glyph.

Within that input, `STEP` pauses both processes before the first user bytecode fetch (`0`) or after `1`–`64` fetches. It counts across both processes, including retries on blocked instructions. ROM instructions do not count. Set `STEP` to `65` (default) to run normally. If the requested step is never reached, the machine shows its final state.

Try `$write p "A.S+!H;run p;write f hi;` with `ss04`. Set `HIST` to `1` to see the shell before launch, then `2` and move `STEP` from `0` to `6` to follow process B. Set `STEP` to `65` and `HIST` to `3` to finish the line. The views below describe the completed program.

| Feature | View | What to look for |
|---|---|---|
| `ss01` | CPU registers | Process B finishes with `00000042` in its accumulator. |
| `ss02` | RAM in hex and ASCII | The first byte of process B's RAM is `41` (`A`). |
| `ss03` | Virtual disk | Bank `01` contains file `p`. Each entry shows the name, parent bank, type (`F` or `D`) and first seven bytes. |
| `ss04` | Disassembly | Process B halts at offset `0006` on `48 HALT`. Try `$write p ++?H;run p;` to see it wait at `0002` on `3F RECV`. |
| `ss05` | Processes and IPC | The shared word is `00000041` and the full mailbox holds `00000042`. |

`PC` is the hexadecimal offset in the code bank. `OP` decodes the bytes currently at that offset. `LAST` shows the last opcode fetched by a user program. Rewrite its file after it halts to see the difference with `$write p H;run p;write p JAB;`.

## System resources

| Resource | Capacity |
|---|---|
| CPU | 32-bit integer arithmetic with wraparound. Up to 16,384 scheduled steps per line and 64 instructions per writable bytecode program. |
| Processes | Two contexts share the CPU, filesystem, terminal and display. Each has private registers, 40 bytes of RAM and one glyph draft. |
| IPC | One shared 32-bit word and a single-message 32-bit mailbox. |
| ROM | `sh` (2,653 bytes) and `bf` (263 bytes) share a 2,944-byte address space. |
| Filesystem | 31 writable entries across all directories. Files, programs, saved glyphs and directories each use one entry. |
| Storage | A shared pool of 256 bytes. An empty file or directory uses no payload bytes. Static monochrome glyphs use 16 bytes each, color or two-master glyphs 29 (up to 16 or 8 glyphs). |
| Names and data | A name is 1–8 characters. A file holds up to 31 bytes. The root can contain one level of directories. |
| Terminal | Up to 39 printable ASCII characters per command (81 for `qr`), including spaces and excluding the final `;`. The output buffer has 224 cells, including one separator per result. The 48 × 16 view shows up to 7 recent commands and a live prompt. Long results wrap after 46 characters. |
| Display | 256 × 256 pixels, 8-bit RGB332 color. The monochrome font maps the same 256 colors to black and white. |

For example, 8 files of 31 bytes each leave 8 bytes for other files. A shorter rewrite or `rm` frees space immediately. If a write returns `FULL`, the previous file stays intact. Long sessions or loops may hit the shaping engine’s processing limit.

## Built-in commands

Brackets mark optional arguments. Names are case-sensitive and cannot contain spaces or `/`.

| Shell and files | Action |
|---|---|
| `help` | Show examples for files, arithmetic, graphics and glyph editing. |
| `echo [text]` | Print text. |
| `ord text` | Print the code points of the original ASCII text, including spaces. The command ends at `;`. |
| `chr hex ...` | Print Unicode scalars (1–6 hex digits, optional `U+`). Missing glyphs use the `.notdef` box. An invalid token rejects the whole batch. |
| `ls` | List the current directory. A trailing `/` marks a directory. |
| `pwd` | Print the current path. |
| `mkdir name` | Create a directory in the root. |
| `cd [name]` | Enter a directory. Use `cd`, `cd /` or `cd ..` to return to the root. |
| `write name [text]` | Create or replace a file. Omit the text to empty it. |
| `cat name` | Print a file. |
| `rm name` | Delete a file. |
| `run name` | Start a bytecode file in the second process. |
| `exec name` | Replace the current process with a bytecode file. |
| `bf name [input]` | Run Brainfuck on 16 wrapping 8-bit cells. Keep the command within 23 characters. `,` reads input or zero at EOF. |
| `exit` | Stop the current shell. |
| `cls` | Clear the terminal and display, then continue in the same directory with files, drafts and processes intact. |
| `bye` | Shut down both processes, clear the screen and ignore later commands. A complete `bye;` command anywhere in the input disables both replay axes for that line. The original text stays visible. |
| `add a b`, `sub a b`, `mul a b` | Add, subtract or multiply signed decimal integers. |

Display coordinates run from 0 to 255 from the top left. Colors include black (0), red (224), green (28), blue (3) and white (255). Each `hex` bitmap has 16 hex digits, two per row from top to bottom, with the high bit on the left.

| Graphics | Action |
|---|---|
| `vga` | Show the test chart. |
| `vga x y [color]` | Write one pixel or omit the color to read it. |
| `fill x0 y0 x1 y1 color` | Fill a rectangle, including both corners. |
| `dma x y hex` | Draw an 8 × 8 bitmap. |
| `wall hex` | Scale an 8 × 8 bitmap to fill the screen. |
| `blit sx sy dx dy w h` | Copy a rectangle from source to destination. Width and height are each 1–16 pixels. |
| `qr text` | Display a QR code for 1–78 printable ASCII characters. Spaces count and `;` ends the command. |

A glyph name is one character. Draft coordinates run from 1 to 8 from the top left. Ending a line with an edit previews the draft automatically.

`type` takes the longest match at each position and substitutes once. Rules are one-byte files in the current directory. Use `rm @fi` or `rm @a` to remove them.

When one master contains the other, strokes thicken from adjacent pixels shared by both masters. Isolated pixels scale from their centers. If each master has pixels the other lacks, all changing pixels in that glyph scale from their centers.

| Glyphs and typesetting | Action |
|---|---|
| `glyph A hex` | Save a bitmap directly to file `A`. |
| `type text` | Mix saved glyphs in the current directory with Geist Mono. Use `\A` to force the original A. |
| `liga fi F` | Map 2–7 characters to a saved glyph or ordinary character. The sequence excludes spaces, `/` and `\`. |
| `salt a A` | Map a single character to an alternate using the same rules. |
| `new A` | Start a blank draft named A. |
| `edit A` | Load a saved glyph into the draft. |
| `axis wght 100 900 400` | Define the session's single axis with a four-character tag (case-sensitive letters and digits), minimum, maximum and default. Values are signed 24-bit integers. |
| `axis wght 700`, `axis wght` | Set the value for subsequent `type` and `show` commands, or reset to the default. Previous output keeps its value. |
| `master 1`, `master 2` | Edit the minimum or maximum drawing. The first switch copies the monochrome draft into both masters. Edits preview the selected master. |
| `pal c1 c2 c3` | Set or replace three RGB332 colors (0–255). The monochrome font draws all three as solid ink. |
| `row n pattern` | Replace eight pixels. Use `.` for transparent, `#` for ink, or `1`, `2`, `3` after `pal`. |
| `set x y`, `clear x y` | Paint with the first color (`#`) or erase a pixel. |
| `flip x`, `flip y` | Mirror left to right or top to bottom. |
| `shift dx dy` | Move by −7 to 7 pixels on each axis, clipping at the edges. Positive values move right or down. |
| `show [A]` | Enlarge the draft or a saved glyph. |
| `dump [A]` | Print the encoded draft or saved glyph. |
| `save [B]` | Write the draft back to its file or save a copy under another name. |

## License

The font uses outlines from [Geist Mono](https://github.com/vercel/geist-font) and is licensed under the [SIL Open Font License 1.1](OFL.txt). The remaining code is licensed under the [MIT License](LICENSE).
