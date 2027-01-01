# OpenType OS

[![CI](https://github.com/stone-zeng/opentype-os/actions/workflows/ci.yml/badge.svg)](https://github.com/stone-zeng/opentype-os/actions/workflows/ci.yml)

English | [中文](README.zh.md)

An OpenType font with an operating system inside.

Inspired by [Slop Sans](https://github.com/context-dot-dev/slopsans) and [Geist Mono Highlight](https://geist-mono-highlight.vercel.app). Implemented with GPT-6.3 Astra, Gemini Neon, and other models.

## Build

Install [uv](https://docs.astral.sh/uv) and Python 3.14 or later, then build with the checked-in assets:

```sh
uv run python -m src.build
```

The build produces monochrome `build/opentype-os.ttf` and color `build/opentype-os-colr.ttf`. Their WOFF2 equivalents, `build/opentype-os.woff2` and `build/opentype-os-colr.woff2`, are intended for web use.

The build embeds the language model from `assets/llm/encoder.npz` and `assets/llm/decoder.npz` and the digit classifier from `assets/ocr/weights.npz`.
Asset sources and licensing information are listed in [assets/README.md](assets/README.md).

## Try it

Apply either font to a text area with line wrapping disabled. Type `$` to start, then end each command with `;`. Keep the input on one line:

```text
$write greeting hello;cat greeting;
```

This creates a file named `greeting` and prints its contents, `hello`.

Other examples to try on separate lines:

- `$glyph A 183C66667E666600;type A\A;show A;` — create a pixel `A`, display it next to the original glyph, and show an enlarged preview. The backslash selects the original glyph.
- `$glyph A 3C42423C42423C00;ocr A;` — recognize the saved bitmap as `8`. Use `ocr;` to read the current draft.
- `$write p ++++++++[>++++++++<-]>+.;bf p;` — write and run a Brainfuck program that prints `A`.
- `$dma 100 120 0066FFFF7E3C1800;blit 100 120 148 120 8 8;` — draw a heart and copy it across the screen.
- `$play pixel;` and `$play vector;` show the default pixel and vector displays. `$play bad-apple;` and `$play naiwa;` select the two videos.
- `$qr https://github.com/stone-zeng/opentype-os;` — display a QR code for this repository.
- `$chrome about:help;chrome <h1>Hello</h1>;` — open the [offline browser](docs/usage.md#offline-browser) and render a heading. Set `HIST=1` to return to the help page.
- `$qc h0 c01 c12;` — display a three-qubit GHZ circuit and its exact outcomes.
- `$game radar 42;` — find the treasure with `CURX` and `CURY`.
- `$game bow 42;` — adjust the range and arc to shoot through the ring and hit the bullseye.
- `$llm what is opentype os;` — ask the built-in GSUB language model a question (`OS inside font.`).

The [video players](docs/display.md#video-players) use `bad-apple.mp4` and `naiwa.mp4` from `assets/videos/` at build time.

Each edit replays the line from the initial state; the caret and copied text still follow the original input. Leave room for 24 rows at 1.3 em per row and 19.2 em of width, or 33.2 em with graphics. Optional layout features control responsive framing: `ss11` stacks active graphics above the terminal (centered with a 2-row gap, auto-collapsing when off), `ss12` limits the terminal to 16 rows, and `ss13` widens it to 48 columns (28.8 em, or 42.8 em with graphics). Disable the `calt` font feature for a compact single-line view.

## Documentation

- [Usage guide](docs/usage.md): commands, examples, limits, and debugging views.
- [How it works](docs/principles.md): shaping, execution, and display fundamentals.
- [System architecture](docs/architecture.md): end-to-end pipeline, feature order, buffer layout, and constraints.
- [Machine](docs/machine.md): execution, instruction dispatch, processes, and storage.
- [Instruction set reference](docs/isa.md): registers, encoding, operands, branches, and resident-only instructions.
- [Font](docs/font.md): generated OpenType tables, optimization passes, outlines, and color.
- [Display](docs/display.md) covers the terminal, graphics, glyph editing, digit recognition, games, video, offline browser, QR codes, and quantum circuits.
- [Language model](docs/llm.md): pure-GSUB bigram encoder and bilinear subword decoder.
- [Debugger](docs/debugger.md): replay controls and diagnostic views.
- [Security](docs/security.md): execution boundaries, spoofing, DoS, and parser risks.
- [References and related projects](docs/references.md): OpenType specifications and comparable font experiments.

## License

The font uses outlines from [Geist Mono](https://github.com/vercel/geist-font) and is licensed under the [SIL Open Font License 1.1](OFL.txt). The remaining code is licensed under the [MIT License](LICENSE). Dataset and video sources are described in [assets/README.md](assets/README.md).
