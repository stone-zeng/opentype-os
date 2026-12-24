# Font construction and OpenType tables

[`src/build.py`](../src/build.py) builds both output fonts with FontTools. Its inputs include the regular and bold Geist Mono fonts under `assets/`; the regular outlines supply terminal text and the bold outlines identify command text. The build requires 1,000 units per em and a 600-unit advance for each imported character. It decomposes source outlines into reusable components and creates composite glyphs for text runs. The generated `.notdef` outline is a visible box; a separate nonzero glyph ID reuses it for missing characters without triggering font fallback.

The build constructs a framebuffer and calls `native.run()` to generate the machine and its rendering lookups. It then gathers all registered glyphs, outlines and metrics, sets the Unicode character map, and installs the layout tables. It writes `build/opentype-os.ttf` first, then adds color tables and writes `build/opentype-os-colr.ttf`. Both variants are also saved in WOFF2 format as `build/opentype-os.woff2` and `build/opentype-os-colr.woff2`. Both variants contain the same machine. Font names differ, and the color font has COLR/CPAL layers in addition to fallback outlines. The builder fixes the font timestamps and copies the font license alongside the outputs. When invoked more than once in one Python process, it reloads the stateful native generator before rebuilding.

## GSUB assembler

[`src/font/ot.py`](../src/font/ot.py) is the table assembler used by the machine and display generators. A field is represented by a set of glyphs; substitutions implement state transitions. `single()` creates mappings for updates, `multi()` expands or removes glyphs, and `chain()` creates contextual rules that invoke nested lookups on selected input positions. The backtrack coverages are supplied nearest first. `add()` can attach a mark filtering set, restricting the glyphs visible to a lookup.

The assembler installs internal state glyphs as GDEF marks and records filtering sets in GDEF. Its GSUB table contains default language systems for `DFLT` and `latn`; feature records refer to lookup indices in the order assembled. Machine execution uses `rlig`, while the display and debugger add their own features. A repeated pass gets a fresh lookup index through `replay()` or `repeat()`, even where the underlying lookup data can be shared. Thus a fixed list of feature lookups acts as a bounded execution schedule. See [Machine implementation](machine.md) for the state layout and scheduler.

### Size and offset constraints

A generated machine needs many substitutions, while OpenType uses 16-bit offsets in several parts of GSUB. The assembler applies several transformations before writing the table:

1. `compact()` combines eligible nested single-substitution mappings when their callers guarantee that the merged mappings cannot change the result. It updates references after combining them.
2. `pack_classes()` groups suitable runs of contextual rules into class-based subtables. It splits a run when coverage sets cannot be packed without ambiguity, preserving rule order within each leading class.
3. `_share_replays()` replaces eligible repeated multi-subtable passes with dispatchers to the original lookup, retaining filtering and cursor behavior for single-input contextual chains.
4. `PackedLookupList` shares identical lookup records and lays out extension headers and bodies to keep 16-bit references in reach. Extension lookup bodies use 32-bit offsets; their own local tables still have their normal offset constraints. `SharedCoverage` caches encoded coverages used by multiple rules.

The build also rejects a font with 16,384 or more GSUB subtables across the lookup list, matching a HarfBuzz validation limit observed by the project. Changes that add rules or repeat passes can therefore fail at table serialization or at this explicit check even if the Python generator itself runs successfully.

## Outlines and color

[`src/font/outlines.py`](../src/font/outlines.py) imports and decomposes Geist Mono characters, composes runs at the fixed advance, and draws bitmap fragments as merged horizontal pixel runs. Zero-advance ink glyphs reuse source outlines in the terminal layout. Other outlines come from the framebuffer, including rectangles and layers used by the graphics display.

[`src/font/color.py`](../src/font/color.py) defines semantic colors for terminal roles and light and dark palettes. It installs COLR version 0 layers and CPAL palettes, with display colors appended after the terminal palette entries. Applications choose the palette; the normal outlines remain available as a monochrome fallback. The framebuffer supplies the additional layers and colors for graphics. [`src/font/morph.py`](../src/font/morph.py) creates pixel outlines at up to 16 interpolation steps, growing from a shared edge or scaling about the center as directed by the display's glyph interpolation logic.

## Verification

The tests load generated fonts from `build/`, so rebuild them after changing the generator and before running the suite. With the source fonts in `assets/`, run:

```sh
uv run ruff format --check .
uv run ruff check .
uv run python -m src.build
uv run python -m pytest
```

The font tests check OpenType assembly, outline and color behavior, and generated variants. Machine and display tests shape actual input to exercise the tables rather than only checking the generator's intermediate data. Changes to lookup packing should be tested through shaping as well as font serialization, since lookup order, mark filtering and cursor movement affect results.
