# Usage guide

For build instructions, see the [README](../README.md#build). Install either TTF variant using your operating system's font installer, then select it in an application that supports OpenType shaping. Use the corresponding WOFF2 file for web use. Color output also requires support for the font's COLR/CPAL tables.

For a dark theme on the web, load `opentype-os-colr.woff2` and apply `font-palette: dark` and a dark background to the element containing the commands. Use `font-palette: light` to switch back.

## Start a session

1. Select OpenType OS in a text area. Turn off line wrapping and leave contextual alternates (`calt`) enabled for the multiline terminal view.
2. Type a single `$` at the start of a line, followed by a command and `;`. For example, type `$echo hello;`.
3. Append more commands to the same line, each ending in `;`: `$echo hello;calc 3 + 2;`. Do not type the displayed prompts or output into the text.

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

Leave room for 24 rows at 1.3 em per row. The terminal uses 19.2 em of width, or 33.2 em with graphics. Disable `calt` for the compact single-line view. The table below shows just the results.

| Input                                                                                                                                 | Output                                                                               |
| ------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------ |
| `$echo hello;`                                                                                                                        | `hello`                                                                              |
| `$ord ABC;`                                                                                                                           | `U+0041 U+0042 U+0043`                                                               |
| `$chr 41 U+0042 43 20 4E2D;`                                                                                                          | `ABC □`                                                                              |
| `$glyph H 0066FFFF7E3C1800;map 2665 H;chr 41 2665 42;`                                                                                | `A♥B` with a custom heart                                                            |
| `$calc 3 + 2;`                                                                                                                        | `5`                                                                                  |
| `$calc 12 + 34;calc 3 - 8;calc 7 * 9;`                                                                                                | `46`<br>`-5`<br>`63`                                                                 |
| `$write f hi;cat f;`                                                                                                                  | `OK`<br>`hi`                                                                         |
| `$mkdir d;cd d;pwd;`                                                                                                                  | `OK`<br>`OK`<br>`/d`                                                                 |
| `$write p -OH;run p;`                                                                                                                 | `OK`<br>`FFFFFFFF`                                                                   |
| `$write p ++++++++[>++++++++<-]>+.;bf p;`                                                                                             | `OK`<br>`A`                                                                          |
| `$write f hello;cls;cat f;`                                                                                                           | `hello`                                                                              |
| `$echo hello;bye;echo ignored;`                                                                                                       | Only the typed input remains                                                         |
| `$game radar 42;`                                                                                                                     | The signal bar fills as the crosshair approaches the treasure.                       |
| `$game bow 42;`                                                                                                                       | Set `CURX=210` and `CURY=190` to hit the target through the ring.                    |
| `$vga;`                                                                                                                               | `OK` and a 256 × 256 test chart                                                      |
| `$qr https://github.com/stone-zeng/opentype-os;`                                                                                      | A scannable QR code for the project URL                                              |
| `$chrome about:help;`                                                                                                                 | `200 OK` and the [offline browser](#offline-browser) quick reference                 |
| `$qc h0 c01 c12;`                                                                                                                     | A GHZ circuit with outcomes `000` and `111`, each with probability 1/2 and phase `+` |
| `$vga 127 128 255;vga 127 128;`                                                                                                       | `OK`<br>`255` and a white pixel near the center                                      |
| `$fill 0 0 255 255 3;`                                                                                                                | A blue screen                                                                        |
| `$wall 3C42A581A599423C;`                                                                                                             | A full-screen smiley                                                                 |
| `$dma 100 120 0066FFFF7E3C1800;blit 100 120 148 120 8 8;`                                                                             | Two small hearts                                                                     |
| `$glyph A 183C66667E666600;glyph B 7C66667C66667C00;type ABBA;`                                                                       | `ABBA` in your own pixel lettering                                                   |
| `$glyph R 001008FC08100000;liga -> R;salt r R;type a->b r \r;`                                                                        | `a→b → r` with a custom arrow and an escaped `r`                                     |
| `$glyph A 3C42423C42423C00;ocr A;edit A;row 4 .#....#.;ocr;`                                                                          | The saved glyph reads as `8` and the edited draft as `0`.                            |
| `$glyph A 183C66667E666600;show A;`                                                                                                   | A full-screen preview of `A`                                                         |
| `$new +;row 4 .######.;set 4 3;set 4 5;`                                                                                              | A live preview of the draft                                                          |
| `$new A;pal 224 252 28;row 3 .111111.;row 4 .222222.;row 5 .333333.;save;type A\A;show A;`                                            | Red, yellow and green stripes beside an original A, plus a large preview             |
| `$glyph A 183C66667E666600;edit A;flip y;save;type A\A;`                                                                              | An upside-down pixel `A` followed by the original Geist Mono `A`                     |
| `$axis FLIP 0 100 0;glyph A 183C66667E666600;edit A;master 2;flip y;save;cls;type A;axis FLIP 50;type A;axis FLIP 100;type A;show A;` | The same glyph at three axis values, with the last one enlarged                      |
| `$axis wght 0 100 50;new X;set 4 4;master 2;row 4 ..###...;set 4 3;set 4 5;save;cls;type X;show X;`                                   | A cross growing from one pixel. Change `50` to adjust the length of its arms.        |
| `$llm what is opentype os;`                                                                                                           | `OS inside font.`                                                                    |

## Debugger views

Use the `HIST` variation axis to replay the same line without editing it. Set it to `0` to boot, `1`–`32` to run through the corresponding command terminator, or `33` (default) to run the full input. If the selected terminator is missing, the full input runs.

Try `$new A;row 1 ...##...;row 2 ..#..#..;set 4 5;flip x;save;show A;`. Move `HIST` from `1` to `5` to watch the draft change. Position `6` saves it to disk and `7` displays the saved glyph.

Within that input, `STEP` pauses both processes before the first user bytecode fetch (`0`) or after `1`–`64` fetches. It counts across both processes, including retries on blocked instructions. ROM instructions do not count. Set `STEP` to `65` (default) to run normally. If the requested step is never reached, the machine shows its final state.

Try `$write p "A.S+!H;run p;write f hi;` with `ss04`. Set `HIST` to `1` to see the shell before launch, then `2` and move `STEP` from `0` to `6` to follow process B. Set `STEP` to `65` and `HIST` to `3` to finish the line. The views below describe the completed program.

| Feature | View                 | What to look for                                                                                                 |
| ------- | -------------------- | ---------------------------------------------------------------------------------------------------------------- |
| `ss01`  | CPU registers        | Process B finishes with `00000042` in its accumulator.                                                           |
| `ss02`  | RAM in hex and ASCII | The first byte of process B's RAM is `41` (`A`).                                                                 |
| `ss03`  | Virtual disk         | Bank `01` contains file `p`. Each entry shows the name, parent bank, type (`F` or `D`) and first seven bytes.    |
| `ss04`  | Disassembly          | Process B halts at offset `0006` on `48 HALT`. Try `$write p ++?H;run p;` to see it wait at `0002` on `3F RECV`. |
| `ss05`  | Processes and IPC    | The shared word is `00000041` and the full mailbox holds `00000042`.                                             |

`PC` is the hexadecimal offset in the code bank. `OP` decodes the bytes currently at that offset. `LAST` shows the last opcode fetched by a user program. Rewrite its file after it halts to see the difference with `$write p H;run p;write p JAB;`.

## System resources

| Resource       | Capacity                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| -------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| CPU            | 32-bit integer arithmetic with wraparound. Up to 16,384 scheduled steps per line and 64 writable-bytecode fetch attempts per process, including blocked retries.                                                                                                                                                                                                                                                                                                                                                                                                             |
| Processes      | Two contexts share the CPU, filesystem, terminal and display. Each has private registers, 40 bytes of RAM and one glyph draft.                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| IPC            | One shared 32-bit word and a single-message 32-bit mailbox.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| ROM            | `sh` and `bf` share 2,991 bytes of usable ROM, including the separator between them.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| Filesystem     | 31 writable entries across all directories. Files, programs, saved glyphs and directories each use one entry.                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| Storage        | A shared pool of 256 bytes. An empty file or directory uses no payload bytes. Static monochrome glyphs use 16 bytes each, color or two-master glyphs 29 (up to 16 or 8 glyphs).                                                                                                                                                                                                                                                                                                                                                                                              |
| Names and data | A name is 1–8 characters. A file holds up to 31 bytes. The root can contain one level of directories.                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| Terminal       | Up to 39 printable ASCII characters per command (81 for `qr`, 72 for `qc`, 103 for `chrome`), including spaces and excluding the prompt and final `;`. The output buffer has 224 cells, including one separator per result. The default 32 × 24 view keeps up to 24 recent commands, wraps any input command across up to 4 lines, and wraps long results after 30 characters. Optional orthogonal layout features: `ss11` (graphics on top, centered with a 2-row gap; auto-collapses when off), `ss12` (16 rows), and `ss13` (48 columns, 46 characters per wrapped line). |
| Display        | 256 × 256 pixels, 8-bit RGB332 color. The monochrome font maps the same 256 colors to black and white.                                                                                                                                                                                                                                                                                                                                                                                                                                                                       |
| Language model | Prompts of 1–35 printable ASCII characters; replies up to 16 printable ASCII characters generated entirely in GSUB. This is a small model trained on a fixed dataset, not a general-purpose assistant; see [Language model](llm.md).                                                                                                                                                                                                                                                                                                                                         |

For example, 8 files of 31 bytes each leave 8 bytes for other files. A shorter rewrite or `rm` frees space immediately. If a write returns `FULL`, the previous file stays intact. Long sessions or loops may hit the shaping engine's processing limit.

## Built-in commands

The shell reads commands from left to right. A program started with `run` can continue executing alongside the shell. The output `OK` indicates a successful operation; errors such as `ERR`, `NOT FOUND` and `FULL` are shown in the terminal. For example, this sequence creates a file in a directory and reads it back:

```text
$mkdir notes;cd notes;write todo hello;ls;cat todo;
```

Use `cd /` to return to the root. Files are local to their directory; `rm` releases their storage for later commands in the same input. The built-in `sh` and `bf` programs appear in the root listing.

Brackets mark optional arguments. Names are case-sensitive and cannot contain spaces or `/`.

### Shell and files

| Command             | Action                                                                                                                                                                                                                 |
| ------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `help`              | Show examples for files, arithmetic, graphics and glyph editing.                                                                                                                                                       |
| `echo [text]`       | Print text.                                                                                                                                                                                                            |
| `llm prompt`        | Generate a reply (up to 16 characters) from a 1–35 character prompt using the [built-in GSUB language model](llm.md).                                                                                                  |
| `ord text`          | Print the code points of the original ASCII text, including spaces. The command ends at `;`.                                                                                                                           |
| `chr hex ...`       | Print Unicode scalars (1–6 hex digits, optional `U+`). Local mappings take precedence over built-in ASCII glyphs. Missing glyphs appear as `.notdef` boxes. An invalid token rejects the whole batch.                  |
| `ls`                | List the current directory. A trailing `/` marks a directory.                                                                                                                                                          |
| `pwd`               | Print the current path.                                                                                                                                                                                                |
| `mkdir name`        | Create a directory in the root.                                                                                                                                                                                        |
| `cd [name]`         | Enter a directory. Use `cd`, `cd /` or `cd ..` to return to the root.                                                                                                                                                  |
| `write name [text]` | Create or replace a file. Omit the text to empty it.                                                                                                                                                                   |
| `cc name source`    | Compile source into a VM bytecode file in the current directory.                                                                                                                                                       |
| `cat name`          | Print a file.                                                                                                                                                                                                          |
| `rm name`           | Delete a file.                                                                                                                                                                                                         |
| `run name`          | Start a bytecode file in the second process. See the [bytecode example](machine.md#a-writable-bytecode-program).                                                                                                       |
| `exec name`         | Replace the current process with a bytecode file.                                                                                                                                                                      |
| `bf name [input]`   | Run Brainfuck on 16 wrapping 8-bit cells. Keep the command within 23 characters. `,` reads input or zero at EOF.                                                                                                       |
| `exit`              | Stop the current shell.                                                                                                                                                                                                |
| `cls`               | Clear the terminal and display, then continue in the same directory with files, drafts and processes intact.                                                                                                           |
| `bye`               | Shut down both processes, clear the screen and ignore later commands. A complete `bye;` command anywhere in the input disables both replay axes for that line. The original text stays visible.                        |
| `calc a op b`       | Calculate with two signed decimal integers and one operator (`+`, `-`, `*` or `/`). Separate each part with one space. Division truncates toward zero; division by zero returns `ERR`. Results wrap around at 32 bits. |

### Compiling a program

`$cc p a=65,do{out a,a++}while a<70;run p;` first prints `OK` for a successful compile, then outputs `ABCDE`. Separate statements in the source with commas; the shell command still ends with `;`. Use `cat p;` to inspect the generated bytecode; its instructions are described in the [instruction set reference](isa.md). You can also enable `ss04`, lower `STEP`, and step through `run p;`.

- Use `=` to assign a variable. `x` is a 32-bit variable shared by both processes. `a` and `b` are process-private 8-bit variables stored in `Q` and `RAM[0]`, respectively. In addition to `=`, assignments support `+=`, `-=`, `*=`, `++` and `--`.
- An operand can be a variable, a decimal integer from 0 to 255, or a single character such as `'A'`, each optionally preceded by `-`. Expressions support `+`, `-`, `*` and unsigned `/`. One contiguous multiplication/division chain is evaluated before additions and subtractions; for example, `hex 3+4*5` multiplies before adding. An expression can contain only one such chain, so independent multiplication or division groups must be split across assignments. Parentheses are not supported.
- Built-in statements include `hex expr` (print eight uppercase hexadecimal digits), `out expr` (print one character), `nl` (newline), `send expr` (send to the mailbox), `recv var` (receive from the mailbox), and `px x y color` (write one pixel). Each of the three `px` arguments must be a single operand, not an expression.
- Control flow supports `if cond{...}`, `while cond{...}` and `do{...}while cond`. A condition can be a single variable (nonzero is true), or a comparison of a variable with one operand using `==`, `!=`, `<` or `>=`. Blocks can appear sequentially, but nesting is not supported.

The compiled bytecode, including the automatic `H`, must fit in 31 bytes. The complete `cc name source` command must also fit in the 40-byte command buffer with one byte left for the terminating NUL, so longer names leave less room for source. Syntax and size errors print `ERR` without creating a file, and an existing target file stays unchanged.

### Graphics

Display coordinates run from 0 to 255 from the top left. Colors include black (0), red (224), green (28), blue (3) and white (255). Each `hex` bitmap has 16 hex digits, two per row from top to bottom, with the high bit on the left.

For example, draw an 8 × 8 heart and copy it to another position:

```text
$dma 100 120 0066FFFF7E3C1800;blit 100 120 148 120 8 8;
```

| Command                  | Action                                                                                                               |
| ------------------------ | -------------------------------------------------------------------------------------------------------------------- |
| `vga`                    | Show the test chart.                                                                                                 |
| `vga x y [color]`        | Write one pixel or omit the color to read it.                                                                        |
| `fill x0 y0 x1 y1 color` | Fill a rectangle, including both corners.                                                                            |
| `dma x y hex`            | Draw an 8 × 8 bitmap.                                                                                                |
| `wall hex`               | Scale an 8 × 8 bitmap to fill the screen.                                                                            |
| `blit sx sy dx dy w h`   | Copy a rectangle from source to destination. Width and height are each 1–16 pixels.                                  |
| `play pixel`             | Show the default pixel display.                                                                                      |
| `play vector`            | Show the default vector display.                                                                                     |
| `play bad-apple`         | Play _Bad Apple!!_ in black and white pixels.                                                                        |
| `play naiwa`             | Play _Laughing Naiwa_ as vector outlines.                                                                            |
| `game radar [seed]`      | Move the crosshair with `CURX` and `CURY` to find the treasure.                                                      |
| `game bow [seed]`        | Adjust range with `CURX` and arc height with `CURY` to shoot through the ring and hit the bullseye.                  |
| `qr text`                | Display a QR code for 1–78 printable ASCII characters. Spaces count and `;` ends the command.                        |
| `chrome target`          | Open a built-in page, inline HTML, or a local file in the [offline browser](#offline-browser).                       |
| `qc gate ...`            | Display a standalone three-qubit Clifford circuit and its exact outcomes. See [Quantum circuits](#quantum-circuits). |

Both games accept a nonnegative decimal seed (default `0`). Radar layouts repeat every 64 seeds and archery layouts every 65,536.

Leave `HIST` and `STEP` at their defaults and advance `TIME` from 0 to 1000 in the host. Fractional values are supported. The two videos play at 10 fps without sound. If a video file is missing at build time, its command shows the corresponding default display instead.

### Offline browser

Type `$chrome about:help;` to see the quick reference. `about:os` shows system information and `about:blank` opens an empty page. Everything runs inside the font without network access. Links, buttons and input fields are visual only.

Each `chrome` command on the same line opens a new tab. For example, `$chrome google.com;chrome github.com;` shows Google on the left and GitHub as the active tab on the right. The strip shows the three most recent tabs. Set `HIST` to an earlier command number to revisit the page and tab strip at that point. Terminal commands keep the tabs open. Running `cls` or switching to another graphical display clears them.

```text
$chrome google.com;chrome http://github.com;chrome nope.xyz;
```

The terminal keeps `200 OK`, `302 Found` and `404 Not Found` on separate lines. Set `HIST` to `1`, `2` and `3` to replay the site, redirect card and missing page. On the 404 page, raise `CURY` from `128` to `255` to make the pixel dinosaur jump. Move `TIME` from `0` to `1000` to scroll the cactus, pebbles and clouds. Try `CURY=245` and `TIME=750` together.

Use one space after `chrome`. The target can contain up to 96 printable ASCII characters, including spaces and any prefix. The address bar shows the first 30 characters and adds an ellipsis for longer addresses. Site matching ignores case, an optional `https://` or `www.` prefix, and a final `/`. Each path must match in full.

Type `$chrome x.com;` to see the first sentence of the [original post](https://x.com/xiangdong_zeng/status/2136542240889774455) on the X timeline. Use `$chrome https://x.com/xiangdong_zeng/status/2136542240889774455;` to read the opening paragraph. Both pages show the same fixed engagement counts and a static video card.

Both `$chrome thetype.com;` and `$chrome https://www.thetype.com/typechat/;` open The Type’s TypeChat page. The title, duration and play button for episode 297 are static.

| Response                | Targets                                                                                                                                                                                                                                                                                                                      |
| ----------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `200 OK`                | `google.com`, `github.com`, `github.com/stone-zeng/opentype-os`, `wikipedia.org` (`wiki.org`), `example.com`, `deepseek.com` (`chat.deepseek.com`), `youtube.com` (`youtu.be`), `x.com`, `chatgpt.com`, `anyway.fm`, `thetype.com` and `thetype.com/typechat/`. Also the three system pages, inline HTML and existing files. |
| `301 Moved Permanently` | `twitter.com` points to `https://x.com`.                                                                                                                                                                                                                                                                                     |
| `302 Found`             | `http://` on a preset site points to HTTPS. `openai.com` and `chat.openai.com` point to `https://chatgpt.com`. The card shows the destination without following it.                                                                                                                                                          |
| `400 Bad Request`       | Empty or overlong target, or an unsupported scheme such as `ftp://`.                                                                                                                                                                                                                                                         |
| `403 Forbidden`         | `admin`, `github.com/admin` or a directory.                                                                                                                                                                                                                                                                                  |
| `404 Not Found`         | Unknown domain, path or missing file.                                                                                                                                                                                                                                                                                        |
| `418 I'm a teapot`      | `teapot` or `google.com/teapot`.                                                                                                                                                                                                                                                                                             |

Try these examples on separate lines.

```text
$chrome <h1>Hello</h1><p>Welcome to <b>OpenType</b>!</p>;
$chrome html:<a href=x>Link</a><hr><input><button>Go</button>;
$chrome data:text/html,<h2>Menu</h2><li><code>A</code></li><li><mark>B</mark></li>;
$write p <h1>Hi</h1><p>A&amp;B</p>;chrome file:///p;
```

- Start inline HTML with `<`, `html:` or `data:text/html,`. The address becomes `about:srcdoc`. Both `file://p` and `file:///p` read `p` in the current virtual directory. Filenames are case-sensitive. A file holds up to 31 bytes, and an empty file gives a blank page. Later edits take effect the next time you open it.
- The 32 × 10 grid wraps at column 32 and clips after row 10. Use `h1`, `h2`, `p`, `div`, `li`, `br` and `hr` for structure. Inline styles and controls include `b`, `strong`, `a`, `code`, `mark`, `button` and `input`. Attributes and unknown tags are stripped. Keep styles shallow. CSS, scripts and table layout are unsupported.
- In inline HTML and in `write` text starting with `<`, the semicolons in `&lt;`, `&gt;`, `&amp;` and `&nbsp;` belong to the text. If the last character is an entity, add a second `;` to finish the command. For example, `$chrome html:&lt;&amp;&gt;;` displays `<&>`.

### Quantum circuits

Each `qc` starts from `|000>` and applies 1–10 gates in order; gate names are lowercase. Qubits `q0`, `q1`, `q2` appear from left to right in bit strings and from top to bottom as circuit wires. Put exactly one ASCII space before each gate, with no trailing space before `;`. The command can be up to 72 characters, excluding `$` and `;` (for example, `qc` followed by ten ` swap01` gates).

Single-qubit gates are `hN`, `xN`, `yN`, `zN` and `sN`, where `N` is `0`, `1` or `2`. Two-qubit gates are `cAB` (controlled X, or CNOT), `czAB` and `swapAB`. The two indices must differ. `cAB` is directional: `A` is the control and `B` is the target, so `c01` and `c10` are different gates. `czAB` and `swapAB` are unchanged when their indices are reversed.

Each nonzero outcome has a probability bar and a relative phase label. The readout `2 X 50%` means that each of two outcomes has probability 50%. Phases are `+`, `−`, `+i` or `−i`, normalized so the first nonzero amplitude is positive. There is no random measurement, arbitrary rotation or T gate. For example, `$qc h0 s0 h0;` produces `000` and `100` with probability 1/2 each and relative phases `+` and `−i`.

The shell reads `qc` directly from the input stream, like `qr`, and validates the whole command before replacing the display. Empty, malformed or overlong circuits return `ERR` and leave the previous display intact. An unfinished command waits for `;`. A valid circuit replaces the previous screen, and later display commands or `cls` replace or clear it as for `qr`. `HIST` replays whole commands, so `$qc h0;qc h0 c01;qc h0 c01 c12;` shows successive circuits at positions 1–3.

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

`ocr` always chooses a digit for a valid bitmap, even a blank one. With two masters, it scores both at the current axis level (0–16) and interpolates the scores; at either endpoint, only one master contributes. Long runs of these requests can exhaust the shaper's operation budget, so keep fewer on one line.

| Command                      | Action                                                                                                                                                                                                                                                     |
| ---------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `glyph A hex`                | Save a bitmap directly to file `A`.                                                                                                                                                                                                                        |
| `type text`                  | Mix saved glyphs in the current directory with Geist Mono. Use `\A` to force the original A.                                                                                                                                                               |
| `liga fi F`                  | Map 2–7 characters to a saved glyph or ordinary character. The sequence excludes spaces, `/` and `\`.                                                                                                                                                      |
| `salt a A`                   | Map a single character to an alternate using the same rules.                                                                                                                                                                                               |
| `map hex H`                  | Assign a code point to glyph `H` using the same hex notation as `chr`. Filenames use `U+` followed by 4–6 uppercase hex digits.                                                                                                                            |
| `new A`                      | Start a blank draft named A.                                                                                                                                                                                                                               |
| `edit A`                     | Load a saved glyph into the draft.                                                                                                                                                                                                                         |
| `axis wght 100 900 400`      | Define the session's single axis with a four-character tag (case-sensitive letters and digits), minimum, maximum and default. Values are signed 24-bit integers.                                                                                           |
| `axis wght 700`, `axis wght` | Set the value for subsequent `type`, `chr`, `show` and `ocr` commands, or reset to the default. Previous output keeps its value.                                                                                                                           |
| `master 1`, `master 2`       | Edit the minimum or maximum drawing. The first switch copies the monochrome draft into both masters. Edits preview the selected master.                                                                                                                    |
| `pal c1 c2 c3`               | Set or replace three RGB332 colors (0–255). The monochrome font draws all three as solid ink.                                                                                                                                                              |
| `row n pattern`              | Replace eight pixels. Use `.` for transparent, `#` for ink, or `1`, `2`, `3` after `pal`.                                                                                                                                                                  |
| `set x y`, `clear x y`       | Paint with the first color (`#`) or erase a pixel.                                                                                                                                                                                                         |
| `flip x`, `flip y`           | Mirror left to right or top to bottom.                                                                                                                                                                                                                     |
| `shift dx dy`                | Move by −7 to 7 pixels on each axis, clipping at the edges. Positive values move right or down.                                                                                                                                                            |
| `show [A]`                   | Enlarge the draft or a saved glyph.                                                                                                                                                                                                                        |
| `ocr [A]`                    | Read one digit from the draft or the single-character file `A` in the current directory. All colors count as ink. Two masters use the current axis value. A missing file returns `NOT FOUND`. A missing draft, invalid file or bad argument returns `ERR`. |
| `dump [A]`                   | Print the encoded draft or saved glyph.                                                                                                                                                                                                                    |
| `save [B]`                   | Write the draft back to its file or save a copy under another name.                                                                                                                                                                                        |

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
