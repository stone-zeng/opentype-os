# AGENTS.md

OpenType OS compiles a dual-process VM, terminal, graphics/multimedia devices, and GSUB ML models into standard OpenType fonts (`build/opentype-os{,-colr}.{ttf,woff2}`), paired with an Astro + SolidJS 2 + Tailwind CSS v4 web preview (`app/`). All runtime behavior lives in OpenType layout/variation tables—do not introduce runtime Python or Wasm dependencies.

## Repository Layout

- `src/build.py` — Font assembly, outlines, `fvar`/`STAT`/`gvar`/`GPOS`/`COLR`/`CPAL`, and WOFF2 compression ([docs/font.md](docs/font.md)).
- `src/font/` — GSUB assembler (`ot.py`), Offset16 packer & capacity inspector (`packing.py`), outlines, and color tables ([docs/font.md](docs/font.md)).
- `src/machine/` — ISA, GSUB CPU/memory/scheduler, resident `sh`/`bf` ROM, and syntax highlighting ([docs/machine.md](docs/machine.md), [docs/isa.md](docs/isa.md)).
- `src/display/` — Terminal (`calt`, `ss11`–`ss13`, `cv01`), framebuffer, bitmap editor, offline browser, QR, quantum circuits, games, video, and LLM/OCR hooks ([docs/display.md](docs/display.md)).
- `src/llm/`, `src/ocr/` — Integer reference models and GSUB compilers ([docs/llm.md](docs/llm.md)).
- `src/debugger/` — `HIST`/`STEP` `FeatureVariations` and `ss01`–`ss05` snapshot views ([docs/debugger.md](docs/debugger.md)).
- `app/` — Static Astro + SolidJS 2 (`@astrojs/solid-js`, `@solidjs/web`) + Tailwind v4 web demo loading `/opentype-os-colr.woff2` from `public/`, with pure-TS helpers and Vitest unit tests under `app/terminal/`.
- `tests/` — Unit and end-to-end HarfBuzz (`uharfbuzz`) tests against compiled fonts in `build/`.
- `docs/` — Paired English (`*.md`) and Chinese (`*.zh.md`) docs; start with [docs/architecture.md](docs/architecture.md) and [docs/usage.md](docs/usage.md).

## Common Commands

```sh
# Build fonts (use --ttf-only for faster Python/HarfBuzz iteration)
uv run python -m src.build
mkdir -p public && cp build/*.woff2 public/

# Inspect glyph, ROM, GSUB Offset16, and subtable headroom
uv run python -m src.font.packing

# Python format, lint, and tests (rebuild fonts after modifying src/)
uv run ruff format --check .
uv run ruff check .
uv run python -m pytest

# Web & Markdown format/lint/typecheck, unit tests, and static build
pnpm check                  # auto-fix formatting: pnpm exec vp check --fix
pnpm test                   # Vitest unit tests under app/ (import from vite-plus/test)
pnpm build                  # preview locally: pnpm dev / pnpm preview
```

## Key Constraints & Conventions

- **Rebuild before testing**: `pytest` shapes the compiled fonts in `build/`; run `src.build` (at least `--ttf-only`) after any `src/` change, and copy `build/*.woff2` to `public/` before checking the web app.
- **OpenType & HarfBuzz limits**: Keep `glyphs <= 65,535`, `post` v2 custom names within 16-bit indices, GSUB `LookupList` head `<= 65,534 B`, extension `Offset16 <= 65,535`, referenced subtables `< 16,384`, and shaping ops/buffer expansion bounded. Check `src.font.packing` and [tests/font/test_capacity.py](tests/font/test_capacity.py).
- **Coordinate & engine safety**: GPOS anchors/deltas must fit signed `int16` (`[-32768, 32767]`). Avoid negative net glyph advances, `GPOS.FeatureVariations`, and deep `MarkMarkPos` chains that hurt HarfBuzz ops or Apple CoreText (Safari/iOS) compatibility.
- **Features vs. variation axes**: `GSUB.FeatureVariations` is first-match-wins and already holds `HIST` × `STEP` + `TIME` (see [docs/architecture.md](docs/architecture.md)). Prefer orthogonal OpenType features (`ssXX`/`cvXX`) over new GSUB axes for discrete layout switches.
- **Web & SolidJS 2**: Keep the terminal `<textarea>` uncontrolled (`defaultValue`, no reactive `value={...}`) so native IME, selection, and undo stay intact. Use Solid 2.0 APIs (`onSettled` for mount/cleanup, `"jsxImportSource": "@solidjs/web"`), and import Vitest helpers from `vite-plus/test`.
- **Parity**: Monochrome and color variants must produce identical shaping runs (`tests/font/test_font_variants.py`). Keep English and `.zh.md` docs (plus `README.md` / `README.zh.md`) in sync when behavior or metrics change.
