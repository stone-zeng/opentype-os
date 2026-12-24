# Machine implementation

OpenType OS executes inside a text shaper. The Python code generates a font; it is not present while a user types. A line beginning with `$` is expanded into glyphs representing the machine, and GSUB substitutions advance its state. The machine is reconstructed from the input on each shaping pass, so editing the line replays the session from boot. See [Font construction](font.md) for how the lookup tables are built and the [display](display.md) and [debugger](debugger.md) notes for presentation and inspection.

## State as glyphs

[`src/machine/native.py`](../src/machine/native.py) assigns a glyph to each possible value of a field. For example, the accumulator's low byte has 256 glyphs; replacing one with another changes its value. A live frame is a sequence containing the active program counter, registers, RAM, disk cells, terminal, display, and other device state. Contextual substitutions match combinations of these glyphs and invoke nested substitutions to update them. GDEF mark filtering lets a lookup see the fields it needs while skipping unrelated state.

The accumulator is a 32-bit word composed of four byte fields, `a`, `z`, `j`, and `k`, with `a` as the low byte. Other fields include a condition flag, code and disk bank selectors, disk and RAM cursors, a return address, an instruction latch, and scratch registers. Byte-wise carry operations implement wrapping arithmetic. Each process has its own registers, 40-byte RAM, and glyph draft. The shared state includes a 32-bit word and a one-message 32-bit mailbox.

Boot expands the initial marker into these fields, initializes the terminal and disk, and turns the input characters into machine input glyphs. The run sequence then executes scheduled CPU and device passes before rendering the final state. Boot also inserts a fallback `[SHAPING LIMIT]` glyph, which is removed on successful completion.

## Programs and instruction dispatch

The shell and Brainfuck interpreter are resident bytecode programs built by [`guest.py`](../src/machine/guest.py) and [`brainfuck.py`](../src/machine/brainfuck.py). The shell starts at ROM offset zero, followed by the Brainfuck image. Each resident file has a 16-byte logical header before its code. ROM also contains inline strings and a switch table for shell dispatch.

The image builder in [`isa.py`](../src/machine/isa.py) normally encodes a branch as an opcode and a two-byte absolute address. In the compact section of the shell, frequent branches have one-byte encodings. Other branches use one byte for the opcode and one for an index into that opcode's target table. The earlier section retains its original layout so programs can still patch the same instruction addresses.

For resident code, the generator groups program counters by opcode and known immediate operands. Dispatch can therefore select handlers from the PC without loading instruction bytes at runtime. This is an optimization of fixed ROM only: comparisons, branches, file operations, and other guest behavior still occur during shaping.

Writable programs use a separate dynamic PC. A fetch reads a three-byte window from the selected file, latches the opcode and any operands, and restores the bytes before execution. Fetching the current bytes matters because a program may modify its own file. Most instructions occupy one byte; immediate instructions use two, while long branches and address operands use three. Short jump encodings and some ROM-only instructions share byte values, so the applicable decoder depends on the code location. The implementation and its tests are the authoritative instruction reference; the shell command `run` starts a writable program in the other process and `exec` replaces the current process.

### A writable bytecode program

The shell command `$write p -OH;run p;` writes three ASCII instruction bytes to file `p` and starts it in the second process. Its accumulator starts at zero: `-` decrements it with 32-bit wraparound, `O` prints the result as hexadecimal, and `H` halts. The output is `FFFFFFFF`.

For instruction names, see [`NAMES` and `JUMPS` in `disasm.py`](../src/debugger/disasm.py). The handlers in [`native.py`](../src/machine/native.py) define the behavior; writable code and ROM can interpret the same byte differently. The `ss04` view can show the current instruction and the last fetched opcode while stepping through a program.

## Scheduling and blocking

There are two process contexts. The scheduler runs the same dispatch lookup for both, parking the second context under distinct glyph names between turns. When both can run, it interleaves their instruction attempts; when the first has exited, the second can use a whole 32-instruction quantum without repeated register swaps. A spawned process starts with cleared registers and RAM.

Input, mailbox, and display operations may block. Their waiting states preserve the PC so the instruction can be retried when the required resource becomes available. A mailbox send waits for an empty mailbox; a receive waits for a full one. The scheduler revisits blocked processes and coordinates display service with CPU passes. The generated schedule provides up to 16,384 scheduled steps per input line. Each process also has a limit of 64 writable-bytecode fetch attempts, including blocked retries; ROM fetches are not charged to that limit. The count survives `exec` and is reset when a process is spawned. The `STEP` debugger axis uses a separate shared countdown of writable-program fetches.

## Virtual disk

The disk presents 32 logical banks: bank zero holds the shell and 31 banks are writable entries. The Brainfuck interpreter occupies an additional read-only bank outside the writable directory. Writable entries have 16-byte headers and up to 31 payload bytes. A shared pool supplies 256 payload bytes across all files; headers and empty entries do not consume this pool. The shell interprets headers for names, parent directory and entry type, and limits the directory tree to one level below root.

Physical payload cells need not be contiguous. Per-bank glyph names and mark filters present each bank's cells in logical order. Header cells and free pool pages are expanded lazily to reduce the amount of state traversed on short sessions. To replace a body, allocation checks whether the new length fits using both free cells and the entry's current body. Only after that check succeeds does it release the old cells and claim the replacement, so a failed write preserves the previous file. Deleting or shortening an entry returns its cells to the pool.

## Where to make changes

- Add or change guest shell behavior in `guest.py`; add native instruction behavior in `native.py` only when guest code cannot express it.
- Keep the address encoding, relocation, and ROM capacity checks in `isa.py` in sync with any instruction format changes.
- Disk access and allocation are in `access_disk()` and `allocate()` in `native.py`; `tests/machine/test_vfs.py` exercises filesystem behavior.
- `tests/machine/test_isa.py` checks linking and the resident images. Other machine tests exercise instruction execution, processes, and the Brainfuck interpreter in a shaper.
