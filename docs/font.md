# Font construction and OpenType tables

[`src/build.py`](../src/build.py) uses Geist Mono Regular for terminal text and Bold for commands. Both source fonts must use 1,000 units per em and a 600-unit advance.

Both faces share the same virtual machine, layout tables and variation axes. The color face adds COLR and CPAL tables.

## GSUB assembler

The [assembler](../src/font/ot.py) represents each field as a set of glyphs. `single()` updates a value, `multi()` expands or removes glyphs, and `chain()` invokes substitutions in context.

GDEF mark filtering sets determine which state glyphs a lookup can see. The order of lookups in `rlig` defines the [execution schedule](machine.md). Repeated passes have distinct indices even when they share lookup data.

### Size and offset constraints

The assembler removes unused lookups and merges compatible substitutions. The [packer](../src/font/packing.py) shares identical records and keeps local offsets within 16 bits. The build limits GSUB to fewer than 16,384 subtable references for HarfBuzz.

Run `uv run python -m src.font.packing` to check glyph and GSUB capacity.

## Outlines and color

[`outlines.py`](../src/font/outlines.py) builds text runs from reusable components and merges adjacent bitmap pixels into horizontal strips. A nonzero glyph ID reuses the `.notdef` outline to display missing characters without triggering font fallback.

[`color.py`](../src/font/color.py) builds COLR v0 layers and light and dark CPAL palettes. Naiwa uses COLR v1 gradients with flat-color v0 and monochrome fallbacks.

## Verification

Tests load the fonts from `build/`. Rebuild after changing the generator. Use `--ttf-only` when testing just the TTF files.

```sh
uv run ruff format --check .
uv run ruff check .
uv run python -m src.build
uv run python -m pytest --ignore=tests/llm
```

To run the full suite, place the complete model export (`encoder.npz`, `decoder.npz`, `model.npz`, `config.json` and `manifest.json`) and dataset splits (`train.jsonl`, `validation.jsonl` and `test.jsonl`) in `assets/llm/`. Then build the model-enabled font and run the tests:

```sh
uv run python -m src.build --with-llm
uv run python -m pytest
```
