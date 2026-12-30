# Instruction set reference

This reference describes the encoding, operands, and effects of every instruction in the OpenType OS virtual machine. It covers bytecode programs written with `write` and the resident-only helper instructions used by the shell and Brainfuck interpreter. Encoding follows [`isa.py`](../src/machine/isa.py), decoding and execution follow [`exec.py`](../src/machine/native/exec.py), and disassembly labels follow [`disasm.py`](../src/debugger/disasm.py).

## Registers and words

Each of the two processes has its own copy of the registers below. The shared word, mailbox, RAM, and filesystem are separate.

| Name              | Width       | Meaning                                                                                                       |
| ----------------- | ----------- | ------------------------------------------------------------------------------------------------------------- |
| `A` (accumulator) | 32 bits     | Byte fields `a`, `z`, `j`, `k`, from low to high                                                              |
| `PRIVATE`         | 32 bits     | Private word with fields `r`, `h`, `i`, `l`, from low to high                                                 |
| `AUX`             | 32 bits     | Auxiliary word with fields `aux0`–`aux3`, from low to high                                                    |
| `SHARED`          | 32 bits     | Word shared by both processes, with fields `m`, `n`, `o`, `p`                                                 |
| `MAILBOX`         | 32 bits     | Single-message mailbox with fields `u`, `v`, `w`, `g`                                                         |
| `F`               | 1 bit       | Condition flag used by comparisons and conditional jumps                                                      |
| `B`               | 0–32        | Data-bank selector: `0` is the shell, `1`–`31` are writable file slots, and `32` is the Brainfuck interpreter |
| `CODE`            | 0–32        | Currently executing code bank, copied from `B` by `X`                                                         |
| `X`               | 0–3007      | Global address cursor stored as bytes `xhi` and `xlo`                                                         |
| `Y`               | 0–39        | Current process's RAM pointer                                                                                 |
| `s`               | 0–39        | Saved `Y`, for routines that need to preserve the pointer                                                     |
| `T`, `Q`          | 8 bits each | Temporary bytes                                                                                               |

32-bit words are little-endian; for example, `A = a + 256z + 65536j + 16777216k`. Addition, subtraction, and multiplication wrap modulo 2³² without setting a carry flag. Use `M` when the sign of `A` matters. The `\!` divide instruction treats its operands as unsigned.

Each instruction changes only the state listed below. The `F` flag is not a generic overflow indicator: `+`, `-`, and `D` leave it alone, and each instruction that does change it defines its own condition.

## Instruction encoding

- Most instructions occupy one byte.
- `"`, `=`, and `\` take one immediate byte and occupy two bytes in total. An immediate is either `0` or a printable ASCII byte in the range `32`–`126`.
- `J`, `T`, `|`, `&`, and `^` take a two-byte address and occupy three bytes in total.
- In a writable program, the 26 bytes `0`–`9` and `a`–`p` are one-byte jumps to absolute addresses `0`–`25`. They do not denote the resident instructions listed later. The debugger displays them as `JUMP 00` through `JUMP 19`.
- A writable program is at most 31 bytes long, and its `PC` starts at `0`. Running past the end of the file behaves like NUL (`END`) and stops the current process; `H` has the same effect.
- An undefined byte in a writable program takes the default path and advances `PC` by one. Do not rely on this as an intentional NOP.

Jump addresses are absolute addresses in the current code space. In a writable program, valid targets are `0`–`30`; a target outside the program ends execution with `[RANGE]`. `^` updates `X`, not `PC`.

### Address encoding

An address consists of two characters: a high digit from the 94-character `HIABC` alphabet and a low digit from the 32-character `ABC` alphabet. Its value is `32 × high_index + low_index`.

```text
ABC   = "0123456789ABCDEFGHIJKLMNOPQRSTUV"
HIABC = ABC + "WXYZabcdefghijklmnopqrstuvwxyz!#$%()*+,-./:?@_[]{}<>|~'&^`=\"\\ "
```

Addresses therefore range from `0` to `3007`. For example, `00` is 0, `0V` is 47, and ` V` is 3007. An assembler can use `src.machine.isa.addr()` to produce the two characters.

## Common instructions

The following instructions have the same meaning in writable programs and the resident ROM. Here `A_low` is the low byte of the accumulator and `RAM[Y]` is the byte at the current RAM pointer.

### Arithmetic, logic, and flags

| Byte              | Name       | Effect                                                                                                | `F`       |
| ----------------- | ---------- | ----------------------------------------------------------------------------------------------------- | --------- |
| `+`               | INC        | `A ← (A + 1) mod 2³²`                                                                                 | unchanged |
| `-`               | DEC        | `A ← (A - 1) mod 2³²`                                                                                 | unchanged |
| `D`               | DOUBLE     | `A ← (2A) mod 2³²`                                                                                    | unchanged |
| `_`               | CLEAR      | `A ← 0`                                                                                               | unchanged |
| `"` _imm_         | LOAD IMM   | `A ← imm`, zero-extending to 32 bits; _imm_ is the byte after the PC                                  | unchanged |
| `=` _imm_         | CMP IMM    | Set `F=1` if `A` equals zero-extended _imm_, otherwise clear it                                       | set       |
| `0x60` (backtick) | TEST ZERO  | Set `F=1` if and only if `A = 0`                                                                      | set       |
| `M`               | TEST SIGN  | Set `F=1` if and only if bit 31 of `A` is set                                                         | set       |
| `N`               | NEGATE     | `A ← (-A) mod 2³²`                                                                                    | unchanged |
| `U`               | LOWERCASE  | Add 32 to an ASCII uppercase letter in `A_low`; leave other values unchanged                          | unchanged |
| `r`               | XOR 30     | `A_low ← A_low XOR 0x30`; leave the other bytes unchanged                                             | unchanged |
| `z`               | TEST DIGIT | Set `F=1` if `A_low` is in the numeric range 0–9, otherwise clear it; this is not an ASCII-digit test | set       |
| `x`               | MUL BY 10  | `A ← (10A) mod 2³²`                                                                                   | unchanged |
| `/`               | DIV BY 10  | Unsigned division by ten: `A ← ⌊A / 10⌋`, with the remainder written to `T`                           | unchanged |
| `u`               | ADD        | `A ← (A + PRIVATE) mod 2³²`                                                                           | unchanged |
| `s`               | SUB        | `A ← (A - PRIVATE) mod 2³²`                                                                           | unchanged |
| `*`               | MUL        | `A ← (A × PRIVATE) mod 2³²`; the calculation leaves the original `A` in `AUX`                         | unchanged |

`\!` is another arithmetic extension; see [Device-call entry](#device-call-entry).

### Data movement and registers

| Byte | Name          | Effect                                                                      | `F`       |
| ---- | ------------- | --------------------------------------------------------------------------- | --------- |
| `R`  | PRIVATE LOAD  | `A ← PRIVATE`                                                               | unchanged |
| `W`  | PRIVATE STORE | `PRIVATE ← A`                                                               | unchanged |
| `L`  | SHARED LOAD   | `A ← SHARED`                                                                | unchanged |
| `S`  | SHARED STORE  | `SHARED ← A`                                                                | unchanged |
| `w`  | SAVE AUX      | `AUX ← A`                                                                   | unchanged |
| `v`  | LOAD AUX      | `A ← AUX`                                                                   | unchanged |
| `C`  | LOAD T        | `A ← zero_extend(T)`                                                        | unchanged |
| `Q`  | LOAD Q        | `A ← zero_extend(Q)`                                                        | unchanged |
| `t`  | STORE T       | `T ← A_low`                                                                 | unchanged |
| `q`  | STORE Q       | `Q ← A_low`                                                                 | unchanged |
| `A`  | ALLOCATE      | Mark `PRIVATE` as allocated so `R` and `W` take effect; it starts allocated | unchanged |
| `F`  | FREE          | Mark `PRIVATE` as free and clear it                                         | unchanged |

`R` and `W` execute only while the private word is allocated. After `F`, they leave the private word alone until `A` allocates it again. Here `A` and `F` are instruction bytes, not the accumulator or the condition flag.

### Cursors and RAM

| Byte       | Name        | Effect                                                             | `F`                                               |
| ---------- | ----------- | ------------------------------------------------------------------ | ------------------------------------------------- |
| `(`        | X ZERO      | `X ← 0`                                                            | unchanged                                         |
| `)`        | X BASE      | `X ← 16`                                                           | unchanged                                         |
| `>`        | X NEXT      | `X ← (X + 1) mod 3008`                                             | set if the new `X` is 47 or 3007, otherwise clear |
| `<`        | X PREV      | `X ← (X - 1) mod 3008`                                             | unchanged                                         |
| `^` _addr_ | SEEK        | `X ← addr`, where _addr_ is a two-character address                | unchanged                                         |
| `{`        | Y ZERO      | `Y ← 0`                                                            | unchanged                                         |
| `}`        | Y NEXT      | `Y ← (Y + 1) mod 40`                                               | set if the new `Y` is 39, otherwise clear         |
| `'`        | Y PREV      | `Y ← (Y - 1) mod 40`                                               | set if the new `Y` is 0, otherwise clear          |
| `Y`        | SAVE Y      | `S ← Y`                                                            | unchanged                                         |
| `y`        | RESTORE Y   | `Y ← S`                                                            | unchanged                                         |
| `,`        | RAM LOAD    | `A ← zero_extend(RAM[Y])`                                          | unchanged                                         |
| `.`        | RAM STORE   | `RAM[Y] ← A_low`                                                   | unchanged                                         |
| `:`        | RAM COMPARE | Set `F=1` if `A` equals zero-extended `RAM[Y]`, otherwise clear it | set                                               |

The X values 47 and 3007, the Y value 39, and the Y value 0 are scan boundaries designed for the resident code, not general carry or borrow flags. `<` does not change `F`.

### Banks, disk, and queries

| Byte | Name          | Effect                                                                    | `F`                                      |
| ---- | ------------- | ------------------------------------------------------------------------- | ---------------------------------------- |
| `[`  | BANK ZERO     | `B ← 0`                                                                   | unchanged                                |
| `]`  | BANK NEXT     | `B ← (B + 1) mod 33`                                                      | set if the new `B` is 0, otherwise clear |
| `B`  | SET BANK      | `B ← (A_low - 48) mod 32`; when `A_low` is `'P'` (80), set `B=32` instead | unchanged                                |
| `G`  | GET CODE BANK | `A ← zero_extend(CODE + 48)`                                              | unchanged                                |
| `V`  | GET BANK      | `A ← zero_extend(B + 48)`                                                 | unchanged                                |
| `@`  | DISK LOAD     | `A ← zero_extend(the byte at address X in bank B)`                        | unchanged                                |
| `%`  | DISK COMPARE  | Set `F=1` if that byte equals `A`, otherwise clear it                     | set                                      |
| `$`  | DISK STORE    | Write `A_low` to address X in bank B                                      | unchanged                                |

With `B` set to `0` or `32`, `@` reads the corresponding resident image; with `B` in `1`–`31`, it accesses a file slot. File-slot access requires the high byte of `X` to be zero and the low byte to be in 0–47; any other address ends with `[RANGE]`. Writing to `B=0` goes through the two-slot ROM patch overlay rather than modifying the read-only image. Writing to `B=32` fails. Signed comparisons and similar operations are assembled from these primitives by the shell.

### Control flow, processes, and I/O

| Byte        | Name          | Effect                                                                                                                | `F`       |
| ----------- | ------------- | --------------------------------------------------------------------------------------------------------------------- | --------- |
| `J` _addr_  | JUMP          | `PC ← addr`                                                                                                           | unchanged |
| `T` _addr_  | JUMP IF SET   | Jump to _addr_ if `F=1`, otherwise continue                                                                           | unchanged |
| `\|` _addr_ | JUMP IF CLEAR | Jump to _addr_ if `F=0`, otherwise continue                                                                           | unchanged |
| `&` _addr_  | CALL          | Save `PC+3` as the return address, then jump to _addr_                                                                | unchanged |
| `~`         | RETURN        | `PC ← return address`                                                                                                 | unchanged |
| `P`         | SPAWN         | Start a process in the second context at the entry point selected by `B`; set `F=1` on success and clear it otherwise | set       |
| `X`         | EXEC          | Set `CODE ← B` and jump to that bank's entry point in the current process                                             | unchanged |
| `K`         | BUSY TEST     | Set `F=1` if `B` is a resident image or the other process's current code bank, otherwise clear it                     | set       |
| `H`         | HALT          | Stop the current process                                                                                              | unchanged |
| NUL         | END           | Stop the current process; also marks the end of a writable program                                                    | unchanged |
| `I`         | INPUT         | Read the next input byte into `A`, zero-extended; block if no input is available                                      | unchanged |
| `E`         | EMIT          | Write `A_low` to the terminal as a character                                                                          | unchanged |
| `#`         | NEWLINE       | Write a terminal newline                                                                                              | unchanged |
| `O`         | OUTPUT HEX    | Print `A` as eight uppercase hexadecimal digits followed by a newline                                                 | unchanged |

Calls have no hardware stack: `&` overwrites the single return address, so nested calls must save it themselves. `X` saves no return address, and `H` stops only the current process, not the other one.

### Writable-program-only instruction

| Byte | Name         | Effect                                                              | `F`       |
| ---- | ------------ | ------------------------------------------------------------------- | --------- |
| `Z`  | SKIP IF ZERO | Skip the next single byte if `A=0`, otherwise continue              | unchanged |
| `!`  | SEND         | Put `A` into the mailbox; block while the mailbox is full           | unchanged |
| `?`  | RECV         | Receive one mailbox word into `A`; block while the mailbox is empty | unchanged |

The writable-program decoder handles these three instructions; the resident ROM does not use them. `Z` skips one byte, not an entire instruction with operands. `!` and `?` stay at the same instruction while blocked and retry when the mailbox state changes.

### Device-call entry

| Byte      | Name  | Effect                                                                         |
| --------- | ----- | ------------------------------------------------------------------------------ |
| `\` _imm_ | VIDEO | Dispatch on the sub-opcode; when `imm` is `'!'`, perform unsigned CPU division |

The disassembler displays this instruction as `VIDEO`. It occupies two bytes. `\!` is a CPU extension: it divides `A` by `PRIVATE` as unsigned integers, writes the quotient to `A` (and leaves the same value in `AUX`), and discards the remainder. Intermediate steps change `F`; callers must not rely on its value afterward. The result for a zero divisor is undefined.

Every other sub-opcode is dispatched to a display device. Its meaning depends on the call site and current device mode. These calls may block, change `F`, or modify graphics state. The [offline browser](display.md#offline-browser) reserves three shell call sites. `\t` checks the command prefix, `\z` streams a request and `\f` snapshots a file. The shell's `E` at `chrome_status` emits the reply indexed by `T`. These special meanings apply only at their respective ROM addresses.

## Resident-ROM-only helper instructions

In a writable program, the bytes below are short jumps. Only the resident shell and Brainfuck interpreter ROM give them these meanings. Most are internal helpers emitted by the shell assembler and should not be treated as a stable user-program API; use the common instructions above when writing guest programs.

| Byte      | Debugger name    | Effect                                                                                                                                |
| --------- | ---------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| `0` _imm_ | EXPECT           | Execute `9`, then compare the loaded byte with the immediate; branch to the error path if they differ                                 |
| `1`       | CALL ONE CHAR    | Compact call to the single-character input routine                                                                                    |
| `2`       | SET Y            | `Y ← A_low mod 40`                                                                                                                    |
| `3`       | J DRAFT CHANGED  | Jump to the draft-changed handler                                                                                                     |
| `4`       | CALL REQUIRE END | Compact call to the end-of-command check                                                                                              |
| `5`       | JUMP OK          | Jump to the success path                                                                                                              |
| `6`       | ERR IF SET       | Branch to the error path if `F=1`                                                                                                     |
| `7`       | CALL DRAW NUMBER | Compact call to the number renderer                                                                                                   |
| `8`       | ERR IF CLEAR     | Branch to the error path if `F=0`                                                                                                     |
| `9`       | NEXT LOAD        | Execute `}` followed by `,`                                                                                                           |
| `a`       | ALLOCATE BODY    | Allocate a payload extent for the current `B` and `length` in the shared pool; set `F=1` on success                                   |
| `b`       | DEC AUX BYTE     | `aux0 ← (aux0 - 1) mod 256`; set `F=1` when the new value is zero                                                                     |
| `c`       | INC PRIV BYTE    | `r ← (r + 1) mod 256`; no overflow check                                                                                              |
| `d`       | GET Y            | `A ← zero_extend(Y)`                                                                                                                  |
| `e`       | DEC PRIV BYTE    | `r ← (r - 1) mod 256`; set `F=1` when the new value is zero                                                                           |
| `f`       | FIND NAME        | Find the next entry, including the resident Brainfuck entry, whose first name byte matches `A_low`; update `B` and set `F=1` if found |
| `g`       | NEXT FILE        | Find the next non-empty bank, update `B`, and set `F=1` if found                                                                      |
| `h`       | SHUTDOWN         | Stop both processes and power off the machine                                                                                         |
| `i`       | SWAP Y           | Swap `Y` and `s`                                                                                                                      |
| `j`       | SET LENGTH       | If `X` is in `[16, 47]`, set `length ← X - 16`; otherwise leave it unchanged                                                          |
| `k`       | BITMAP LENGTH    | `length ← 16`                                                                                                                         |
| `l`       | INC T            | `T ← (T + 1) mod 256`                                                                                                                 |
| `m`       | DEC T            | `T ← (T - 1) mod 256`                                                                                                                 |
| `n`       | SWITCH           | Dispatch through an inline jump table emitted by the shell assembler; the instruction has no fixed length                             |
| `o`       | PREFETCH         | Refresh the read-only cache for the bank selected by `B`                                                                              |
| `p`       | RAM CLEAR        | Clear `RAM[Y]` through `RAM[39]`                                                                                                      |
| `;`       | PUTS             | Emit the bytes following it up to NUL as terminal text; handled by the ROM text path                                                  |

`0` consumes one immediate byte. The lengths of `n` and `;` depend on the inline data that follows them. The compact calls `1`, `4`, and `7` target fixed shell routines and are not general call targets. To inspect a particular build, use its disassembly together with `NAMES` and `JUMPS` in [`disasm.py`](../src/debugger/disasm.py).

## A short program

This program stores 2 in `PRIVATE`, clears the accumulator, adds 3, adds `PRIVATE`, prints the result in hexadecimal, and halts:

```text
$write p ++W_+++uOH;run p;
```

`++` raises `A` to 2; `W` stores `A` in `PRIVATE`; `_` clears `A`; `+++` produces 3; `u` adds `PRIVATE`; `O` prints `00000005`; and `H` halts. The terminal shows `OK | 00000005`.

The one-byte program `H`, written with `$write p H;run p;`, halts as soon as it is fetched and displays only the shell's `OK`.
