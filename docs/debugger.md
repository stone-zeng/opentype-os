# Debugger implementation

The debugger presents snapshots of the same machine that produces the normal terminal. It uses two variation axes to select how much work to replay and five stylistic sets to choose a view. Its implementation lives in [`src/debugger/`](../src/debugger).

## Replay axes

`history.py` creates `HIST` and `STEP` in `fvar` and `STAT`. Their defaults are the maximum values, selecting normal replay without an axis-imposed pause or input cutoff. The font has no variable outlines for these axes: GSUB FeatureVariations select `rvrn` lookups instead. The lookup choices for both axes can apply together. Conditions are arranged so the first matching variation handles the pair before either axis alone.

`HIST=0` stops before any command; values 1–32 select the input prefix through that semicolon. The selected lookup marks the boot character, then substitutions count delimiters and discard the remaining raw input before the input FIFO is created. If the requested delimiter is absent, no suffix is discarded and the full line runs. At the default value, 33, no prefix lookup is selected.

`STEP=0` pauses before the first user bytecode fetch, and 1–64 allow the corresponding number of fetches across both processes. Retried blocked instructions count; ROM instructions do not. The default, 65, does not pause execution. If the requested count is not reached, the final machine state is shown. A complete `bye;` command in the input disables both selections for that line; the guest must still reach the command to shut down.

## Snapshot views

`views.py` captures state after scheduling and before the terminal consumes it. Each enabled feature tries to claim a marker; the first enabled view to claim it replaces the normal display. It copies or converts the selected state into display markers and ink, hides the normal device output, and positions the result using the terminal's cell bases. Capturing is display-only and does not run another guest program.

| Feature | Snapshot | Implementation |
| --- | --- | --- |
| `ss01` | Registers for both processes | `views.py` converts register bytes to hexadecimal ink. An unallocated second process is labeled `NOT CREATED`. |
| `ss02` | Both RAM banks | `views.py` maps each byte to two hexadecimal digits and a printable character, or `.` for a non-printable byte. |
| `ss03` | Writable filesystem banks | `disk.py` reads bank headers and the first seven payload bytes, including bodies fragmented in the shared pool. Empty banks do not expose stale header bytes. |
| `ss04` | Current instruction and last fetched opcode | `disasm.py` reads ROM or writable program bytes at the saved position, decodes the opcode, and displays applicable operands and process status. |
| `ss05` | Process states and IPC | `views.py` displays the shared word, mailbox value and occupancy, and scheduler quantum. |

For disassembly, the current `PC` and `OP` describe the code at the current position. `LAST` records the last opcode fetched by a user program; it can differ from `OP`, including when a program file is rewritten after execution. Instruction bytes are captured before status tags replace the process PCs.

## Tests

`tests/debugger/` covers history selection, stepping, disassembly, disk snapshots and the views. These tests shape inputs with the debugger features enabled and inspect the resulting display, including interactions with machine state.
