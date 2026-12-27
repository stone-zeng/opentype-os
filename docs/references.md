# References and related projects

## OpenType and shaping

- [OpenType Layout common table formats](https://learn.microsoft.com/en-us/typography/opentype/spec/chapter2): scripts, languages, features, lookups, lookup flags and FeatureVariations. This is the starting point for how a shaper selects and applies layout rules.
- [GSUB — Glyph Substitution](https://learn.microsoft.com/en-us/typography/opentype/spec/gsub): single, multiple and contextual substitutions. OpenType OS uses these to represent and update machine state.
- [GDEF — Glyph Definition](https://learn.microsoft.com/en-us/typography/opentype/spec/gdef): glyph classes and mark glyph sets. The machine uses mark filtering to let a lookup see selected state fields.
- [GPOS — Glyph Positioning](https://learn.microsoft.com/en-us/typography/opentype/spec/gpos): positioning and mark attachment. The terminal and framebuffer use positioning to arrange output across a two-dimensional area.
- [fvar — Font Variations](https://learn.microsoft.com/en-us/typography/opentype/spec/fvar): variation axis ranges and defaults. The debugger combines axes with GSUB FeatureVariations to select replay behavior.
- [COLR — Color](https://learn.microsoft.com/en-us/typography/opentype/spec/colr) and [CPAL — Color Palette](https://learn.microsoft.com/en-us/typography/opentype/spec/cpal): color glyph layers and palettes used by the color variant.
- [HarfBuzz shaping and shape plans](https://harfbuzz.github.io/shaping-and-shape-plans.html): an introduction to shaping text into positioned glyphs. The project's tests use HarfBuzz to exercise the generated font.

For a walkthrough of how these pieces fit together here, see [How OpenType OS works](principles.md). The [font implementation](font.md) describes the generated tables and their size constraints.

## Related projects

These projects use fonts as computational or interactive media, but they do not all execute in the same way. OpenType OS uses a fixed schedule of ordinary GSUB lookups to update state glyphs; it does not require a Wasm shaper or use TrueType hinting as its CPU.

| Project | Mechanism | What to compare |
| --- | --- | --- |
| [Shellvetica](https://eieio.games/shellvetica) | A Unix-like environment uses shaping substitutions and invisible glyphs to maintain state. Commands use space followed by `\` as Enter. | Both present a shell within a single text run. Compare Shellvetica's Unix-style tools and input with OpenType OS's bytecode machine and graphics. |
| [Arc Font](https://taylor.fyi/smartfonts/arcfont/) | An interactive OpenType smart font (by the author of Shellvetica) that simulates a web browser: typing addresses, navigation commands (e.g. `\` to switch pages, `v` to scroll), or search terms renders page views inside a text run. | Compare an application-specific interactive browser UI built with shaping rules against OpenType OS's general-purpose VM, terminal, and graphics devices. |
| [Fontemon](https://www.coderelay.io/fontemon.html) | GSUB ligatures and contextual substitutions select precomputed frames and branches. Its [technical explanation](https://github.com/mmulet/code-relay/blob/main/markdown/HowIDidIt.md) describes the finite-state design. | Both replay typed input through font rules; Fontemon encodes scenes and choices ahead of time, while OpenType OS updates registers, memory and devices. |
| [Geist Markdown](https://geist-markdown.vercel.app) | A Geist-based font experiment for presenting Markdown. | Compare formatting plain input through a font with OpenType OS's terminal display. Its detailed table structure has not been independently verified here. |
| [Geist Mono Highlight](https://geist-mono-highlight.vercel.app) | A compact syntax classification model is encoded in GSUB substitutions; color glyphs show its results. | Compare computation encoded in glyph substitutions: syntax classification here, a scheduled bytecode machine in OpenType OS. |
| [Font with Built-In Syntax Highlighting](https://blog.glyphdrawing.club/font-with-built-in-syntax-highlighting) | Contextual substitutions select colored glyph variants for patterns in code; COLR supplies their colors. | A focused example of GSUB and COLR working together. Its pattern matching is limited and does not replace a full parser. |
| [Slop Sans](https://github.com/context-dot-dev/slopsans) | Contextual substitutions identify phrases and select colored glyphs. Its [design notes](https://github.com/context-dot-dev/slopsans/blob/main/DESIGN.md) also describe a GPOS-based scoring feature read by the editor through text widths. | Compare text matching, color and the use of positioning as a numeric output channel. The project's editor has additional features outside the font. |
| [HarfBuzz Wasm examples](https://github.com/harfbuzz/harfbuzz-wasm-examples) | Example fonts embed custom WebAssembly shaping code, including a calculator and experimental layout engines. | Contrast executable shaping code with a pre-generated schedule of OpenType lookups. These examples require a HarfBuzz build with Wasm shaper support. |
| [llama.ttf](https://fuglede.github.io/llama.ttf) | A font packages a language model and inference engine for the HarfBuzz Wasm shaper. | A larger computation embedded in a font, executed through Wasm rather than GSUB; it requires a compatible Wasm-enabled HarfBuzz environment. |
| [TTF-DOOM](https://github.com/4RH1T3CT0R7/ttf-doom) | A compiler emits TrueType hinting bytecode for a raycaster that moves glyph contours. JavaScript handles movement and other game logic; a canvas draws overlays. | Compare a stack-based hinting VM and outline manipulation with GSUB state and positioned glyphs. |

The [HarfBuzz Wasm shaper documentation](https://github.com/harfbuzz/harfbuzz/blob/main/docs/wasm-shaper.md) describes the interface and its scope. Support for that optional shaper should not be assumed from OpenType support alone.

## Curated lists

For broader indexes of computational, interactive, and experimental OpenType font projects compiled by others:

- [Smart Fonts (taylor.fyi/smartfonts)](https://taylor.fyi/smartfonts/): a curated showcase of smart-font experiments.
- [Curated font-project list on X (@SouthChizi)](https://x.com/SouthChizi/status/2137089949442916681): a community-compiled list of related experimental font projects.
