# OpenType OS

[![CI](https://github.com/stone-zeng/opentype-os/actions/workflows/ci.yml/badge.svg)](https://github.com/stone-zeng/opentype-os/actions/workflows/ci.yml)

An OpenType font with an operating system inside.

## Build

```sh
uv run python build.py
```

The output is `build/opentype-os.ttf`.

## Development

```sh
uv run ruff format .
uv run ruff check .
```

## License

The font and its glyph data (`pixels.py`) are licensed under the [SIL Open Font License 1.1](OFL.txt). The remaining code is licensed under the [MIT License](LICENSE).
