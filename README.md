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

Apply either font to a text field. Start the line with `~` and end each command with `;`. Each edit replays the whole line from the initial state.

| Input | Output |
|---|---|
| `~echo hello;` | `hello` |
| `~add 3 2;` | `5` |
| `~add 12 34;sub 3 8;mul 7 9;` | `46 \| -5 \| 63` |
| `~write f hi;cat f;` | `OK \| hi` |
| `~mkdir d;cd d;pwd;` | `OK \| OK \| /d` |
| `~write p -OH;run p;` | `OK \| FFFFFFFF` |
| `~glyph A 183C66667E666600;glyph B 7C66667C66667C00;type ABBA;` | ABBA in your own pixel lettering |
| `~glyph A 183C66667E666600;show A;` | A full-screen preview of A |
| `~new +;row 4 .######.;set 4 3;set 4 5;` | A live preview of the draft |
| `~glyph A 183C66667E666600;edit A;flip y;save;type A\A;` | An upside-down pixel A followed by the original Geist Mono A |
| `~vga;` | `OK` and a 256 × 256 test chart |
| `~vga 127 128 255;vga 127 128;` | `OK \| 255` and a white pixel near the center |
| `~fill 0 0 255 255 3;` | A blue screen |
| `~wall 3C42A581A599423C;` | A full-screen smiley |
| `~dma 100 120 0066FFFF7E3C1800;blit 100 120 148 120 8 8;` | Two small hearts |

Coordinates start at the top left and run from 0 to 255. RGB332 colors include black (0), red (224), green (28), blue (3) and white (255).

- `vga x y color` draws a pixel. Omit the color to read it.
- `fill x0 y0 x1 y1 color` fills a rectangle, including both corners.
- `dma x y hex` draws an 8 × 8 bitmap. Supply two hex digits per row, starting at the top, with the high bit on the left. `wall hex` scales the same bitmap to fill the screen.
- `blit sx sy dx dy w h` copies a rectangle from the source to the destination. Both dimensions can be 1 to 16 pixels.
- `glyph A hex` saves an 8 × 8 bitmap in file `A` using the same 16 hex digits as `dma`. Each glyph uses one of the three writable file slots.
- `type text` mixes saved glyphs in the current directory with Geist Mono. Use `\A` to force the original A.
- `new A` starts a blank draft. `edit A` opens a saved glyph. The last edit on a line previews the draft automatically.
- `row 3 .##..##.` replaces a row. `set x y` and `clear x y` edit one pixel. Rows and columns run from 1 to 8, starting at the top left.
- `flip x` mirrors left to right and `flip y` mirrors top to bottom. `shift 1 -1` moves right one pixel and up one, clipping at the edges. Each offset ranges from −7 to 7.
- `show` enlarges the draft and `dump` prints its hex digits. Add a name to inspect a saved glyph. `save` writes the draft back and `save B` saves a copy.

## Development

```sh
uv run ruff format .
uv run ruff check .
```

## License

The font uses outlines from [Geist Mono](https://github.com/vercel/geist-font) and is licensed under the [SIL Open Font License 1.1](OFL.txt). The remaining code is licensed under the [MIT License](LICENSE).
