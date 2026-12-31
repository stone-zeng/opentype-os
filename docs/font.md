# Font construction and OpenType tables

[`build.py`](../src/build.py) uses Geist Mono Regular for terminal text and Bold for commands. Both source fonts must use 1,000 units per em and a 600-unit advance.

Both faces share the same virtual machine, layout tables (`GDEF`, `GSUB` v1.1 with `FeatureVariations`, `GPOS`), and variation tables (`fvar`, `STAT`, `gvar` for `HIST`, `STEP`, `CURX`, `CURY`, and `TIME`). The color face adds `COLR` and `CPAL` tables. See [System architecture](architecture.md) for how features and variation axes execute together.

## GSUB assembler

The [assembler](../src/font/ot.py) represents each field as a set of glyphs. `single()` updates a value, `multi()` expands or removes glyphs, `chain()` invokes substitutions in context, and `add()` also accepts raw subtables such as `LigatureSubst` and `ReverseChainSingleSubst` (used by the [language model](llm.md)).

GDEF classifies internal state glyphs as marks (`GlyphClassDef = 3`) and assigns `MarkGlyphSetsDef` filters so each lookup sees only the fields it needs. Lookups in `rlig` define the main [execution schedule](machine.md), `rvrn` and `rclt` carry `FeatureVariations` for replay and video playback, `ss01`–`ss05` implement debugger views, `calt` builds the 32 × 24 terminal grid, and `ss11`–`ss13` provide orthogonal responsive layout overrides (`ss11` graphics on top across GSUB/GPOS, `ss12` 16 rows in GSUB, `ss13` 48 columns in GSUB). Repeated passes have distinct lookup indices (`replay()` / `repeat()`) even when they share physical lookup records.

### Optimization passes and offset constraints

Before writing the table, `Assembler.install()` runs four passes to fit inside OpenType's 16-bit offset limits and HarfBuzz's validation bounds:

1. **`prune_lookups()`**: Drops unreachable lookups and canonicalizes identical nested `SingleSubst`, `MultipleSubst`, and Format 3 `ChainContextSubst` lookups (run before and after compaction).
2. **`compact()`** merges compatible nested `SingleSubst` and `MultipleSubst` actions within the 16-bit payload limit. It tracks which input glyphs must remain unmapped for every caller. Actions with unknown inputs stay separate.
3. **`pack_classes()`**: Splits Format 3 contextual lookups at coverage-overlap boundaries and merges disjoint runs into Format 2 class-based `ChainContextSubst` subtables.
4. **`_share_replays()`**: Wraps multi-subtable lookups replayed three or more times in a single-subtable dispatcher so total referenced subtables stay below HarfBuzz's 16,384 limit.

During serialization, [`PackedLookupList`](../src/font/packing.py) deduplicates lookup records and orders them by increasing size. Only the start of the last record must fit in the first 64 KiB. Private 8-byte `ExtensionSubst` headers fill spare space between records. Shared headers follow all their owners, in first-use order. They address bodies with 32-bit offsets. `ExtensionBodies` batches these bodies in 64 KiB groups so fontTools can reuse coverage, class and sequence tables.

Run `uv run python -m src.font.packing` to inspect glyph, `post` v2 name, ROM, GSUB size, lookup-head, extension-offset, and subtable-reference capacity.

## Outlines and color

[`outlines.py`](../src/font/outlines.py) builds text runs from reusable components and merges adjacent bitmap pixels into horizontal strips. A nonzero glyph ID reuses the `.notdef` outline to display missing characters without triggering font fallback.

[`color.py`](../src/font/color.py) builds COLR v0 layers and light and dark CPAL palettes. Naiwa uses COLR v1 gradients with flat-color v0 and monochrome fallbacks.

On macOS, Firefox can fall back to the first palette when a COLR layer is itself a color base. For the browser and its terminal lines, [`setup_palette_layers()`](../src/display/framebuffer.py) points theme colors at plain Geist Mono outlines or single-component glyphs. The components reuse `transfer` IDs that GSUB consumes before painting. They follow the original outlines through `gvar`, so the 404 animation needs only one set of deltas.
