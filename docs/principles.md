# How OpenType OS works

OpenType OS uses text shaping as its execution environment. The Python builder generates a font containing the machine, its programs and its display rules. At use time, a text application supplies a line of text to a shaping engine; the engine applies the font's OpenType layout tables and returns positioned glyphs for the application to draw. The Python builder is not involved in that pass.

## From text to glyphs

A font maps characters to glyphs, the shapes used to draw text. A shaping engine can then replace glyphs with other glyphs through the GSUB table and position them through GPOS. These tables normally support typography: a substitution might form a ligature, and positioning might attach an accent to a letter. The rules can depend on neighboring glyphs, and a single match can invoke other lookups. OpenType OS uses the same mechanisms to encode and update machine state.

For example, imagine a register that can hold a byte. The font can have 256 distinct glyphs, one for each value. A substitution from the glyph for `0` to the glyph for `1` represents an increment. A contextual rule can perform that substitution only when other glyphs represent the right instruction and program state. The actual machine has many fields and instructions, but follows the same idea: the identity of a glyph carries a value, and a substitution changes it. Internal glyphs need not have visible outlines.

The shaping buffer contains a sequence of these state glyphs alongside input and output. GDEF marks and mark filtering sets allow lookups to consider selected fields while skipping unrelated ones. This lets the machine manipulate registers, RAM and other state within the same glyph sequence. See [System architecture](architecture.md) for the end-to-end pipeline and buffer layout, [Machine implementation](machine.md) for instruction dispatch and scheduling, and [Font construction](font.md) for the table assembler.

## One line, one replay

A line beginning with `$` supplies both the boot marker and the input. During shaping, the font expands the marker into an initial machine state, converts the line into input glyphs and runs a fixed schedule of GSUB lookups. The resident shell consumes commands terminated by `;`; it can also start a second process running bytecode. Files, memory and display state are represented inside the shaping buffer.

The result is a replay of the entire line, not a persistent process attached to the text editor. For `$write f hi;cat f;`, the file is created and read during that shaping pass. Removing the `write` command changes the next replay; it does not delete a host file. The application still owns the original text, so copying or moving the caret follows that text rather than the displayed terminal output.

GSUB does not provide an unbounded execution loop here. The builder emits repeated lookup passes to supply a finite execution budget; the program counter and other state determine what each pass does. The machine has additional limits on memory, storage and writable-program instructions. A shaping engine can impose its own processing limits. The [usage guide](usage.md#system-resources) lists the capacities and the [machine notes](machine.md#scheduling-and-blocking) describe scheduling.

## Turning state into a screen

After execution, substitutions expand any pending `llm` requests through the [built-in GSUB language model](llm.md), then turn the surviving terminal output and display state into drawable glyphs. With `calt` enabled, the terminal uses zero-advance ink glyphs attached to cell bases by GPOS. Their offsets create the appearance of rows and columns even though the input contains no line breaks. The framebuffer uses positioned glyphs for pixels and larger uniform regions. The color font adds COLR/CPAL layers; the monochrome font uses ordinary outlines. See [Display implementation](display.md) for scanout and graphics.

The debugger uses the same replay model. The `HIST` and `STEP` variation axes select alternate GSUB behavior so a shaping pass can stop at an earlier command or user instruction. Stylistic sets select diagnostic views of the resulting state. These controls do not inspect a separate running process; they cause the line to be shaped again with different settings. See [Debugger implementation](debugger.md).

## Boundaries

The font cannot access the host filesystem or retain its virtual disk between shaping passes. Its display is a shaped glyph run, not a window or a terminal emulator: rendering, clipping, selection, feature controls and color support depend on the application and shaping engine. The OS terminology describes the virtual machine and services implemented by the font; it does not imply a host operating-system kernel or native processes.

For the OpenType specifications and a comparison with other font experiments, see [References and related projects](references.md).
