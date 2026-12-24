# Usage guide

For build instructions, see the [README](../README.md#build). Install either TTF variant using your operating system's font installer, then select it in an application that supports OpenType shaping. Use the corresponding WOFF2 file for web use. Color output also requires support for the font's COLR/CPAL tables.

## Start a session

1. Select OpenType OS in a text area. Turn off line wrapping and leave contextual alternates (`calt`) enabled for the multiline terminal view.
2. Type a single `$` at the start of a line, followed by a command and `;`. For example, type `$echo hello;`.
3. Append more commands to the same line, each ending in `;`: `$echo hello;add 3 2;`. Do not type the displayed prompts or output into the text.

The rendered screen is generated from that line. It is not a system terminal: commands do not access the host filesystem, and the apparent files and other state exist only as a result of replaying the text. Editing the line starts again from the initial state, so removing or changing an earlier command also changes what follows. Save the input text if you want to restore the session later.

The caret, selection and copied text refer to the underlying single line, even though the font draws several rows. If the screen is clipped, make the text area larger and allow room above and below the baseline. Applications differ in their support for font features, variation axes and colored glyphs; the debugger views below require a way to set stylistic sets and variation values.

## Examples

The font draws `$` for input and `>` for output. For example, type `$mkdir d;cd d;pwd;` to see

```text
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
| --- | --- |
| `$echo hello;` | `hello` |
| `$ord ABC;` | `U+0041 U+0042 U+0043` |
| `$chr 41 U+0042 43 20 4E2D;` | `ABC □` |
| `$glyph H 0066FFFF7E3C1800;map 2665 H;chr 41 2665 42;` | `A♥B` with a custom heart |
| `$add 3 2;` | `5` |
| `$add 12 34;sub 3 8;mul 7 9;` | `46`<br>`-5`<br>`63` |
| `$write f hi;cat f;` | `OK`<br>`hi` |
| `$mkdir d;cd d;pwd;` | `OK`<br>`OK`<br>`/d` |
| `$write p -OH;run p;` | `OK`<br>`FFFFFFFF` |
| `$write p ++++++++[>++++++++<-]>+.;bf p;` | `OK`<br>`A` |
| `$write f hello;cls;cat f;` | `hello` |
| `$echo hello;bye;echo ignored;` | Only the typed input remains |
| `$game;` or `$game 42;` | A treasure radar with a hidden target |
| `$bow;` or `$bow 42;` | An archery range with a gold ring and a bullseye |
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

Enter `$game 42;` to start a treasure hunt. The shell uses the nonnegative decimal seed to calculate the treasure's position. Seeds 0–63 give 64 different positions, which repeat every 64 seeds. Use the same seed to replay a round. Omitting the seed in `$game;` selects seed 0.

Use your application's font variation controls to move the crosshair. Increase `CURX` to move right and `CURY` to move down. Both range from 0 to 255 and start at 128. As you approach the treasure, the `SIGNAL` bar fills from left to right. The color font uses a blue-to-orange gradient. When the bar fills completely, the rings and grid disappear, an open chest marks the treasure, and three fireworks burst across the display. Move away to restore the radar.

Enter `$bow 42;` to try archery. Increase `CURX` to shoot farther and `CURY` to raise the arc. Aim the arrowhead at the bullseye and the highest point of the curve at the center of the ring. When both line up, `HIT` appears above the range and sparks surround both targets. The fine dashed trajectory has a gradient in the color font, and its final dash joins the arrowhead. Grazing the solid upper or lower rim of the ring truncates the trajectory. Missing the ring entirely leaves it intact. The font checks the shot as you adjust the axes. There is no separate release step.

Try `CURX=210` and `CURY=190` for seed 42. Each axis allows six units on either side of the ideal shot. There are 16 × 16 target combinations, and the pattern repeats every 65,536 seeds. The target coordinates range from 15 to 240 for `CURX` and 10 to 235 for `CURY`, in steps of 15. As in the treasure hunt, the seed is a nonnegative decimal integer and defaults to zero.

## Debugger views

Use the `HIST` variation axis to replay the same line without editing it. Set it to `0` to boot, `1`–`32` to run through the corresponding semicolon, or `33` (default) to run the full input. If the selected semicolon is missing, the full input runs.

Try `$new A;row 1 ...##...;row 2 ..#..#..;set 4 5;flip x;save;show A;`. Move `HIST` from `1` to `5` to watch the draft change. Position `6` saves it to disk and `7` displays the saved glyph.

Within that input, `STEP` pauses both processes before the first user bytecode fetch (`0`) or after `1`–`64` fetches. It counts across both processes, including retries on blocked instructions. ROM instructions do not count. Set `STEP` to `65` (default) to run normally. If the requested step is never reached, the machine shows its final state.

Try `$write p "A.S+!H;run p;write f hi;` with `ss04`. Set `HIST` to `1` to see the shell before launch, then `2` and move `STEP` from `0` to `6` to follow process B. Set `STEP` to `65` and `HIST` to `3` to finish the line. The views below describe the completed program.

| Feature | View | What to look for |
| --- | --- | --- |
| `ss01` | CPU registers | Process B finishes with `00000042` in its accumulator. |
| `ss02` | RAM in hex and ASCII | The first byte of process B's RAM is `41` (`A`). |
| `ss03` | Virtual disk | Bank `01` contains file `p`. Each entry shows the name, parent bank, type (`F` or `D`) and first seven bytes. |
| `ss04` | Disassembly | Process B halts at offset `0006` on `48 HALT`. Try `$write p ++?H;run p;` to see it wait at `0002` on `3F RECV`. |
| `ss05` | Processes and IPC | The shared word is `00000041` and the full mailbox holds `00000042`. |

`PC` is the hexadecimal offset in the code bank. `OP` decodes the bytes currently at that offset. `LAST` shows the last opcode fetched by a user program. Rewrite its file after it halts to see the difference with `$write p H;run p;write p JAB;`.

## System resources

| Resource | Capacity |
| --- | --- |
| CPU | 32-bit integer arithmetic with wraparound. Up to 16,384 scheduled steps per line and 64 writable-bytecode fetch attempts per process, including blocked retries. |
| Processes | Two contexts share the CPU, filesystem, terminal and display. Each has private registers, 40 bytes of RAM and one glyph draft. |
| IPC | One shared 32-bit word and a single-message 32-bit mailbox. |
| ROM | `sh` (2,703 bytes) and `bf` (263 bytes) share 2,992 addressable ROM positions, including a separator between them. |
| Filesystem | 31 writable entries across all directories. Files, programs, saved glyphs and directories each use one entry. |
| Storage | A shared pool of 256 bytes. An empty file or directory uses no payload bytes. Static monochrome glyphs use 16 bytes each, color or two-master glyphs 29 (up to 16 or 8 glyphs). |
| Names and data | A name is 1–8 characters. A file holds up to 31 bytes. The root can contain one level of directories. |
| Terminal | Up to 39 printable ASCII characters per command (81 for `qr`), including spaces and excluding the final `;`. The output buffer has 224 cells, including one separator per result. The 48 × 16 view shows up to 7 recent commands and a live prompt. Long results wrap after 46 characters. |
| Display | 256 × 256 pixels, 8-bit RGB332 color. The monochrome font maps the same 256 colors to black and white. |

For example, 8 files of 31 bytes each leave 8 bytes for other files. A shorter rewrite or `rm` frees space immediately. If a write returns `FULL`, the previous file stays intact. Long sessions or loops may hit the shaping engine's processing limit.

## Built-in commands

The shell reads commands from left to right. A program started with `run` can continue executing alongside the shell. The output `OK` indicates a successful operation; errors such as `ERR`, `NOT FOUND` and `FULL` are shown in the terminal. For example, this sequence creates a file in a directory and reads it back:

```text
$mkdir notes;cd notes;write todo hello;ls;cat todo;
```

Use `cd /` to return to the root. Files are local to their directory; `rm` releases their storage for later commands in the same input. The built-in `sh` and `bf` programs appear in the root listing.

Brackets mark optional arguments. Names are case-sensitive and cannot contain spaces or `/`.

### Shell and files

| Command | Action |
| --- | --- |
| `help` | Show examples for files, arithmetic, graphics and glyph editing. |
| `echo [text]` | Print text. |
| `ord text` | Print the code points of the original ASCII text, including spaces. The command ends at `;`. |
| `chr hex ...` | Print Unicode scalars (1–6 hex digits, optional `U+`). Local mappings take precedence over built-in ASCII glyphs. Missing glyphs appear as `.notdef` boxes. An invalid token rejects the whole batch. |
| `ls` | List the current directory. A trailing `/` marks a directory. |
| `pwd` | Print the current path. |
| `mkdir name` | Create a directory in the root. |
| `cd [name]` | Enter a directory. Use `cd`, `cd /` or `cd ..` to return to the root. |
| `write name [text]` | Create or replace a file. Omit the text to empty it. |
| `cat name` | Print a file. |
| `rm name` | Delete a file. |
| `run name` | Start a bytecode file in the second process. See the [bytecode example](machine.md#a-writable-bytecode-program). |
| `exec name` | Replace the current process with a bytecode file. |
| `bf name [input]` | Run Brainfuck on 16 wrapping 8-bit cells. Keep the command within 23 characters. `,` reads input or zero at EOF. |
| `exit` | Stop the current shell. |
| `cls` | Clear the terminal and display, then continue in the same directory with files, drafts and processes intact. |
| `bye` | Shut down both processes, clear the screen and ignore later commands. A complete `bye;` command anywhere in the input disables both replay axes for that line. The original text stays visible. |
| `add a b`, `sub a b`, `mul a b` | Add, subtract or multiply signed decimal integers. |

### Graphics

Display coordinates run from 0 to 255 from the top left. Colors include black (0), red (224), green (28), blue (3) and white (255). Each `hex` bitmap has 16 hex digits, two per row from top to bottom, with the high bit on the left.

For example, draw an 8 × 8 heart and copy it to another position:

```text
$dma 100 120 0066FFFF7E3C1800;blit 100 120 148 120 8 8;
```

| Command | Action |
| --- | --- |
| `vga` | Show the test chart. |
| `vga x y [color]` | Write one pixel or omit the color to read it. |
| `fill x0 y0 x1 y1 color` | Fill a rectangle, including both corners. |
| `dma x y hex` | Draw an 8 × 8 bitmap. |
| `wall hex` | Scale an 8 × 8 bitmap to fill the screen. |
| `blit sx sy dx dy w h` | Copy a rectangle from source to destination. Width and height are each 1–16 pixels. |
| `play pixel` | Show the pixel player calibration screen. |
| `play vector` | Show the vector player calibration screen. |
| `game [seed]` | Display the treasure radar with an optional nonnegative decimal seed. Adjust `CURX` and `CURY` to play. |
| `bow [seed]` | Start an archery round. Adjust range with `CURX` and arc height with `CURY`. |
| `qr text` | Display a QR code for 1–78 printable ASCII characters. Spaces count and `;` ends the command. |

The players use static 128 × 96 calibration cards. Move `TIME` from 0 to 1000 to step through all 48 positions, from frame 1 to frame 48. At 12 fps the test takes four seconds. The host supplies the clock. No movies are bundled, and the shell does not yet support creating clips or recording the VM.

### Glyphs and typesetting

For example, start a draft, paint one row, save it, and use it in text:

```text
$new A;row 4 .######.;save;type A;show A;
```

`show` displays an enlarged preview, while `type` includes the saved glyph in terminal output. To revise a saved glyph, use `edit A`, apply changes, then `save`; use `save B` to write a copy under another name. A draft can also be previewed before saving.

A glyph name is one character. Draft coordinates run from 1 to 8 from the top left. Ending a line with an edit previews the draft automatically.

`type` takes the longest match at each position and substitutes once. Rules are one-byte files in the current directory. Use `rm @fi` or `rm @a` to remove them.

`map 2665 H` creates or replaces the file `U+2665` in the current directory. Its only byte is the glyph name `H`. Each `chr 2665` reads the latest saved version of `H`, showing a box if the file is missing or invalid. Use `cat U+2665` to check the mapping or `rm U+2665` to remove it. Mappings affect only `chr`.

When one master contains the other, strokes thicken from adjacent pixels shared by both masters. Isolated pixels scale from their centers. If each master has pixels the other lacks, all changing pixels in that glyph scale from their centers.

| Command | Action |
| --- | --- |
| `glyph A hex` | Save a bitmap directly to file `A`. |
| `type text` | Mix saved glyphs in the current directory with Geist Mono. Use `\A` to force the original A. |
| `liga fi F` | Map 2–7 characters to a saved glyph or ordinary character. The sequence excludes spaces, `/` and `\`. |
| `salt a A` | Map a single character to an alternate using the same rules. |
| `map hex H` | Assign a code point to glyph `H` using the same hex notation as `chr`. Filenames use `U+` followed by 4–6 uppercase hex digits. |
| `new A` | Start a blank draft named A. |
| `edit A` | Load a saved glyph into the draft. |
| `axis wght 100 900 400` | Define the session's single axis with a four-character tag (case-sensitive letters and digits), minimum, maximum and default. Values are signed 24-bit integers. |
| `axis wght 700`, `axis wght` | Set the value for subsequent `type`, `chr` and `show` commands, or reset to the default. Previous output keeps its value. |
| `master 1`, `master 2` | Edit the minimum or maximum drawing. The first switch copies the monochrome draft into both masters. Edits preview the selected master. |
| `pal c1 c2 c3` | Set or replace three RGB332 colors (0–255). The monochrome font draws all three as solid ink. |
| `row n pattern` | Replace eight pixels. Use `.` for transparent, `#` for ink, or `1`, `2`, `3` after `pal`. |
| `set x y`, `clear x y` | Paint with the first color (`#`) or erase a pixel. |
| `flip x`, `flip y` | Mirror left to right or top to bottom. |
| `shift dx dy` | Move by −7 to 7 pixels on each axis, clipping at the edges. Positive values move right or down. |
| `show [A]` | Enlarge the draft or a saved glyph. |
| `dump [A]` | Print the encoded draft or saved glyph. |
| `save [B]` | Write the draft back to its file or save a copy under another name. |

## Troubleshooting

- **The input stays on one line:** check that the selected font is OpenType OS and `calt` is enabled. Disabling `calt` intentionally selects the compact single-line view.
- **A command has no result:** make sure the input starts with `$` and the command ends with `;`. An unfinished command remains input until its semicolon is added.
- **The screen is clipped or overlaps other text:** disable wrapping and give the font enough horizontal and vertical space. The terminal and graphics extend beyond the input line's ordinary height.
- **A write returns `FULL`:** remove or shorten files to free entries or shared payload space. A failed write leaves the previous file intact.
- **`[IPC WAIT]` appears:** a process is waiting to send to a full mailbox or receive from an empty one. Check the other process and use `ss05` to inspect the mailbox.
- **`[CPU LIMIT]` appears:** a process has exhausted its writable-bytecode fetch budget, which includes blocked retries. Shorten the program or its loops, or check for blocked instructions.
- **`[OUTPUT LIMIT]` appears:** the output buffer is full. Produce less output, or use `cls` before the buffer fills.
- **`[LIMIT]` or `[SHAPING LIMIT]` appears:** execution or shaping reached its processing limit. Shorten the input or reduce loops and drawing operations.
- **`[RANGE]` appears:** an operation used an invalid machine or display address. Check its arguments and bounds.
