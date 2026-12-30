# Debugger implementation

The debugger presents snapshots of the same machine that produces the normal terminal. It uses two variation axes to select how much work to replay and five stylistic sets to choose a view. Its implementation lives in [`src/debugger/`](../src/debugger).

## Replay axes

`HIST` and `STEP` control replay through GSUB FeatureVariations. Conditions for both axes take precedence over single-axis conditions.

`HIST=0` stops before any command. Values 1–32 select the input through the corresponding command terminator. The selected lookup marks the boot character. Before counting delimiters, [`protect_entities`](../src/display/browser/markup.py) marks the semicolons inside supported [HTML entities](usage.md#offline-browser) as printable input. Substitutions then discard the suffix before boot builds the FIFO. If the requested terminator is absent, the full line runs. At the default value, 33, no prefix lookup is selected.

`STEP=0` pauses before the first user bytecode fetch, and 1–64 allow the corresponding number of fetches across both processes. Retried blocked instructions count; ROM instructions do not. The default, 65, does not pause execution. If the requested count is not reached, the final machine state is shown. A complete `bye;` command in the input disables both selections for that line; the guest must still reach the command to shut down.

## Snapshot views

[`views.py`](../src/debugger/views.py) captures state after scheduling and before the terminal consumes it. Each enabled feature tries to claim a marker; the first enabled view to claim it replaces the normal display. It copies or converts the selected state into display markers and ink, hides the normal device output, and positions the result using the terminal's cell bases. Capturing is display-only and does not run another guest program.

| Feature | Snapshot                                    | Implementation                                                                                                                                                                           |
| ------- | ------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ss01`  | Registers for both processes                | [`views.py`](../src/debugger/views.py) converts register bytes to hexadecimal ink. An unallocated second process is labeled `NOT CREATED`.                                               |
| `ss02`  | Both RAM banks                              | [`views.py`](../src/debugger/views.py) maps each byte to two hexadecimal digits and a printable character, or `.` for a non-printable byte.                                              |
| `ss03`  | Writable filesystem banks                   | [`disk.py`](../src/debugger/disk.py) reads bank headers and the first seven payload bytes, including bodies fragmented in the shared pool. Empty banks do not expose stale header bytes. |
| `ss04`  | Current instruction and last fetched opcode | [`disasm.py`](../src/debugger/disasm.py) reads ROM or writable program bytes at the saved position, decodes the opcode, and displays applicable operands and process status.             |
| `ss05`  | Process states and IPC                      | [`views.py`](../src/debugger/views.py) displays the shared word, mailbox value and occupancy, and scheduler quantum.                                                                     |

For disassembly, the current `PC` and `OP` describe the code at the current position. `LAST` records the last opcode fetched by a user program; it can differ from `OP`, including when a program file is rewritten after execution. Instruction bytes are captured before status tags replace the process PCs.
