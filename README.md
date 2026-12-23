# OpenType OS

[![CI](https://github.com/stone-zeng/opentype-os/actions/workflows/ci.yml/badge.svg)](https://github.com/stone-zeng/opentype-os/actions/workflows/ci.yml)

An OpenType font with an operating system inside.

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
| `~vga;` | `OK` and a 256 × 256 test chart |
| `~vga 127 128 16383;vga 127 128;` | `OK \| 16383` and a dot near the center |

Use `vga x y color` to draw a pixel and `vga x y` to read it. Coordinates run from 0 to 255, starting at the top left. Color values range from 0 to 16383.

## Development

```sh
uv run ruff format .
uv run ruff check .
```

## License

The font uses outlines from [Geist Mono](https://github.com/vercel/geist-font) and is licensed under the [SIL Open Font License 1.1](OFL.txt). The remaining code is licensed under the [MIT License](LICENSE).
