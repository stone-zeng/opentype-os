"""Display-only snapshots of the running OpenType machine."""

from collections.abc import Callable, Mapping

from src.debugger import disasm, disk
from src.display.framebuffer import Framebuffer
from src.font.color import Color
from src.font.outlines import ADVANCE

CPU, RAM, DISK, DISASM, IPC = VIEWS = ("ss01", "ss02", "ss03", "ss04", "ss05")


def install(video: Framebuffer, stops: disasm.StopAddresses) -> None:
    """Capture state after scheduling, before the terminal consumes it."""
    tty = video.terminal
    # The first enabled feature claims the boot marker. Even when multiple
    # sets are enabled, only one view can replace the terminal.
    modes = {tag: video.cpu.g(f"debug.{tag}") for tag in VIEWS}
    for tag, marker in modes.items():
        video.cpu.a.add(
            [
                video.cpu.chain([video.cpu.overrun], [], ahead=[video.cpu.powered_off]),
                video.cpu.apply(video.cpu.overrun, [video.cpu.const(video.cpu.overrun, marker)]),
            ],
            [video.cpu.overrun, video.cpu.powered_off],
            tag=tag,
        )

    # Mark data before removing the normal device and terminal display. Ink and
    # placeholders are marks, so the snapshot can be assembled without changing
    # the positions of the remaining state in the shaping buffer.
    digits = {}
    for ch in "0123456789ABCDEF":
        name = video.cpu.g(f"debug.value.{ord(ch)}", ch, ADVANCE, internal=False)
        video.cpu.output_colors[name] = Color.NUMBER
        digits[ch] = tty.ink(name)
    chars = {}
    for n in range(32, 127):
        name = video.cpu.g(f"debug.char.{n}", chr(n), ADVANCE, internal=False)
        chars[n] = tty.ink(name)
    zero_name = video.cpu.g("debug.zero.48", "0", ADVANCE, internal=False)
    video.cpu.output_colors[zero_name] = Color.SEPARATOR
    zero = tty.ink(zero_name)
    hi, lo, asc = (video.cpu.g("debug.ram." + s) for s in ("hi", "lo", "ascii"))
    payload = {
        glyph: [
            hi,
            (zero if n == 0 else digits[f"{n:02X}"[0]]),
            lo,
            (zero if n == 0 else digits[f"{n:02X}"[1]]),
            asc,
            chars[n if 32 <= n < 127 else 46],
        ]
        for n, glyph in video.cpu.ram.items()
    }

    # Each numeric byte is converted to ink before the CPU registers are
    # discarded. Distinct placeholders give every digit a fixed coordinate.
    digit_positions = {}

    def register(
        field: Mapping[int, str], tag: str, row: int, col: int, name: str, width: int = 2
    ) -> None:
        places = [video.cpu.g(f"debug.{name}.{i}") for i in range(width)]
        digit_positions.update({place: tty.cells[row, col + i] for i, place in enumerate(places)})
        mapping = {}
        for value, glyph in field.items():
            word = f"{value:0{width}X}"
            mapping[glyph] = [
                part
                for place, ch in zip(places, word, strict=True)
                for part in (place, zero if value == 0 else digits[ch])
            ]
        mode = modes[tag]
        video.cpu.a.add(
            [video.cpu.a.rule(field.values(), video.cpu.multi(mapping, tag=None), back=[mode])],
            video.cpu.vis(field, mode),
            tag=tag,
        )

    def address_register(
        high: Mapping[int, str], low: Mapping[int, str], row: int, col: int, name: str
    ) -> None:
        # X holds two bytes. RET uses base 32, so the bottom three bits of
        # its row complete the low byte. Color only an all-zero word gray.
        places = [video.cpu.g(f"debug.{name}.{i}") for i in range(4)]
        digit_positions.update({place: tty.cells[row, col + i] for i, place in enumerate(places)})

        def byte(field: Mapping[int, str], offset: int, convert: Callable[[int], int]) -> int:
            return video.cpu.multi(
                {
                    glyph: [
                        places[offset],
                        digits[f"{convert(n):02X}"[0]],
                        places[offset + 1],
                        digits[f"{convert(n):02X}"[1]],
                    ]
                    for n, glyph in field.items()
                },
                tag=None,
            )

        radix = len(low)
        rows_per_byte = 256 // radix
        upper = byte(high, 0, lambda n: n // rows_per_byte)
        clear = video.cpu.multi(
            {
                high[0]: [places[0], zero, places[1], zero],
                low[0]: [places[2], zero, places[3], zero],
            },
            tag=None,
        )
        rules = [video.cpu.chain([high[0], low[0]], [(1, clear), (0, clear)], back=[modes[CPU]])]
        for i in range(rows_per_byte):
            lower = byte(low, 2, lambda n, i=i: i * radix + n)
            rules.append(
                video.cpu.chain(
                    [video.cpu.vals(high)[i::rows_per_byte], video.cpu.vals(low)],
                    [(1, lower), (0, upper)],
                    back=[modes[CPU]],
                )
            )
        video.cpu.a.add(rules, video.cpu.vis(high, low, modes[CPU]), tag=CPU)

    registers: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("ACC", tuple(video.cpu.word[::-1])),
        ("PRIV", tuple(video.cpu.private[::-1])),
        ("X", ("xhi", "xlo")),
        ("Y", ("y",)),
        ("FLAG", ("f",)),
        ("CODE", ("code",)),
        ("IR", ("ir",)),
        ("FUEL", ("fuel",)),
        ("BANK", ("b",)),
        ("T", ("t",)),
        ("Q", ("q",)),
        ("RET", ("rethi", "retlo")),
    )
    for process, bank in enumerate((video.cpu.reg, video.cpu.parked)):
        column = 6 + process * 24
        for row, (label, keys) in enumerate(registers, 1):
            if label == "RET":
                address_register(bank["rethi"], bank["retlo"], row, column, f"cpu{process}.ret")
                continue
            if label == "X":
                address_register(bank["xhi"], bank["xlo"], row, column, f"cpu{process}.x")
                continue
            for index, key in enumerate(keys):
                register(
                    bank[key],
                    CPU,
                    row,
                    column + index * 2,
                    f"cpu{process}.{key}",
                )
    for row, keys in ((5, "ponm"), (6, "gwvu")):
        for index, key in enumerate(keys):
            register(video.cpu.reg[key], IPC, row, 12 + index * 2, f"ipc.{key}")
    mailbox_tags = {n: video.cpu.g(f"debug.mailbox.{n}") for n in range(2)}
    video.cpu.a.add(
        [
            video.cpu.a.rule(
                video.cpu.reg["mailbox"].values(),
                video.cpu.move(video.cpu.reg["mailbox"], mailbox_tags),
                back=[modes[IPC]],
            )
        ],
        video.cpu.vis(video.cpu.reg["mailbox"], modes[IPC]),
        tag=IPC,
    )

    disk_snapshot = disk.capture(video, modes[DISK], chars, digits)
    disasm_snapshot = disasm.capture(video, modes[DISASM], stops, digits)
    # Status tags replace the PCs, so read the instruction bytes first.
    instruction_status = capture_status(video, modes[DISASM], DISASM)
    status_tags = capture_status(video, modes[IPC], IPC)
    hide_display(video, modes)
    action = video.cpu.multi(payload, tag=None)
    video.cpu.a.add(
        [video.cpu.a.rule(video.cpu.ram.values(), action, back=[[modes[RAM], asc]])],
        video.cpu.vis(video.cpu.ram, modes[RAM], asc),
        tag=RAM,
    )

    # Reserve the screen width after both RAM banks have been emitted.
    video.cpu.a.add(
        [
            video.cpu.a.rule(
                video.dma.scratch,
                video.cpu.multi(
                    {video.dma.scratch: [video.dma.scratch, tty.debug_width]}, tag=None
                ),
                back=[list(modes.values())],
            )
        ],
        video.cpu.vis(video.dma.scratch, modes),
        tag=VIEWS,
    )

    # A byte contributes three marks; number them in stream order while the
    # previous base selects its coordinate. This also handles repeated bytes.
    positions = []
    for process in range(2):
        for address_offset in range(video.cpu.RAM):
            row = process * 7 + 1 + address_offset // 8
            col = address_offset % 8
            positions += [
                (hi, tty.cells[row, 4 + col * 3]),
                (lo, tty.cells[row, 5 + col * 3]),
                (asc, tty.cells[row, 30 + col]),
            ]
    rules = []
    for i in range(1, len(positions)):
        mark, cell = positions[i]
        rules.append(
            video.cpu.a.rule(mark, video.cpu.const(mark, cell), back=[positions[i - 1][1]])
        )
    rules.append(
        video.cpu.a.rule(positions[0][0], video.cpu.const(positions[0][0], positions[0][1]))
    )
    video.cpu.a.add(rules, [hi, lo, asc], tag=RAM)

    def text(row: int, col: int, value: str, role: Color | None = None) -> list[str]:
        result = []
        for offset, ch in enumerate(value):
            if role is None:
                ink = chars[ord(ch)]
            else:
                name = video.cpu.g(f"debug.role{int(role)}.{ord(ch)}", ch, ADVANCE, internal=False)
                video.cpu.output_colors[name] = role
                ink = tty.ink(name)
            result.extend((tty.cells[row, col + offset], ink))
        return result

    labels = text(0, 0, "PROCESS A RAM", Color.COMMAND) + text(7, 0, "PROCESS B RAM", Color.COMMAND)
    for process in range(2):
        for line in range(5):
            labels += text(process * 7 + 1 + line, 0, f"{line * 8:02X}", Color.SEPARATOR)

    def cpu_panel(col: int, prefix: str) -> list[str]:
        cpu_labels = text(0, col, f"PROCESS {prefix}", Color.COMMAND)
        for row, (label, _) in enumerate(registers, 1):
            cpu_labels += text(row, col, label)
        return cpu_labels

    first_cpu = cpu_panel(0, "A")
    cpu_labels = first_cpu + cpu_panel(24, "B")
    ipc_labels = (
        text(0, 0, "PROCESSES AND IPC", Color.COMMAND)
        + text(5, 0, "SHARED")
        + text(6, 0, "MAILBOX")
        + text(8, 0, "QUANTUM")
        + text(8, 12, f"{video.cpu.QUANTUM} STEPS")
    )
    # The scheduler allocates the second register bank on the first spawn.
    # An unallocated bank has no values, so omit its register labels as well.
    alloc = video.cpu.g("allocChild")
    missing = text(0, 24, "PROCESS B", Color.COMMAND) + text(0, 34, "NOT CREATED", Color.SEPARATOR)
    empty_cpu = video.cpu.multi({modes[CPU]: first_cpu + missing}, tag=None)
    video.cpu.a.add(
        [video.cpu.a.rule(modes[CPU], empty_cpu, ahead=[alloc])], [modes[CPU], alloc], tag=CPU
    )
    video.cpu.sub(digit_positions, tag=(CPU, IPC))
    ipc_labels += text(2, 0, "PROCESS A") + text(3, 0, "PROCESS B")
    video.cpu.multi(
        {
            tag: text(
                6, 22, "EMPTY" if n == 0 else "FULL", Color.SEPARATOR if n == 0 else Color.SUCCESS
            )
            for n, tag in mailbox_tags.items()
        },
        tag=IPC,
    )
    video.cpu.multi(
        {
            tag: text(
                2 + process,
                12,
                label,
                Color.ERROR if label in ("FAULT", "TIMEOUT", "OUTPUT LIMIT") else Color.SEPARATOR,
            )
            for (process, label), tag in status_tags.items()
        },
        tag=IPC,
    )
    panels = {
        modes[CPU]: cpu_labels,
        modes[RAM]: labels,
        modes[DISK]: disk.render(video, disk_snapshot, text),
        modes[DISASM]: disasm.render(video, disasm_snapshot, text, instruction_status),
        modes[IPC]: ipc_labels,
    }
    video.cpu.multi(panels, tag=VIEWS)


def capture_status(video: Framebuffer, mode: str, tag: str) -> dict[tuple[int, str], str]:
    """Map the active and parked PCs, including wait reasons, to status markers."""
    status_tags = {}

    def status_tag(process: int, label: str) -> str:
        key = (process, label)
        if key not in status_tags:
            status_tags[key] = video.cpu.g(f"debug.{tag}.status.{process}.{label}")
        return status_tags[key]

    astates = [
        (video.cpu.vis(video.cpu.pendingPC, video.cpu.end), "WAIT INPUT"),
        (video.cpu.vals(video.wait), "WAIT VIDEO"),
        ([video.cpu.done], "HALT"),
        ([video.cpu.fault], "FAULT"),
        ([video.cpu.overflow], "OUTPUT LIMIT"),
        ([video.cpu.timeout], "TIMEOUT"),
        (video.cpu.pc_all, "RUNNING"),
    ]
    apcs = video.cpu.vis(video.cpu.anchor, video.cpu.pendingPC, video.wait)
    arules = [
        video.cpu.a.rule(
            video.cpu.pc_all,
            video.cpu.const(video.cpu.pc_all, status_tag(0, label)),
            back=[mode],
            ahead=[video.cpu.reg["blocked"][n]],
        )
        for n, label in ((1, "WAIT SEND"), (2, "WAIT RECV"))
    ]
    arules += [
        video.cpu.a.rule(values, video.cpu.const(values, status_tag(0, label)), back=[mode])
        for values, label in astates
    ]
    video.cpu.a.add(arules, video.cpu.vis(apcs, mode, video.cpu.reg["blocked"]), tag=tag)

    bpcs = video.cpu.vis(video.cpu.otherpc, video.cpu.pendingB, video.park)
    alloc = video.cpu.g("allocChild")
    brules = [
        video.cpu.a.rule(
            video.cpu.inactive,
            video.cpu.const(video.cpu.inactive, status_tag(1, "NOT CREATED")),
            back=[video.cpu.vals(video.cpu.sleep), mode],
            ahead=[alloc],
        ),
        *[
            video.cpu.a.rule(
                bpcs, video.cpu.const(bpcs, status_tag(1, label)), back=[video.cpu.sleep[n], mode]
            )
            for n, label in ((3, "WAIT SEND"), (4, "WAIT RECV"))
        ],
        video.cpu.a.rule(
            video.cpu.vals(video.cpu.pendingB),
            video.cpu.const(video.cpu.pendingB, status_tag(1, "WAIT INPUT")),
            back=[video.cpu.vals(video.cpu.sleep), mode],
        ),
    ]
    bstates = [
        ([video.cpu.inactive], "HALT"),
        ([video.cpu.otherpc[video.cpu.end]], "WAIT INPUT"),
        (video.cpu.vals(video.park), "WAIT VIDEO"),
        ([video.cpu.otherpc[video.cpu.fault]], "FAULT"),
        ([video.cpu.otherpc[video.cpu.timeout]], "TIMEOUT"),
        ([video.cpu.otherpc[video.cpu.overflow]], "OUTPUT LIMIT"),
        ([video.cpu.otherpc[p] for p in video.cpu.pc_all], "RUNNING"),
    ]
    brules += [
        video.cpu.a.rule(
            values,
            video.cpu.const(values, status_tag(1, label)),
            back=[video.cpu.vals(video.cpu.sleep), mode],
        )
        for values, label in bstates
    ]
    video.cpu.a.add(brules, video.cpu.vis(bpcs, mode, alloc, video.cpu.sleep), tag=tag)
    # HALT and wait reasons still take precedence over a debugger pause.
    for process in range(2):
        live = status_tag(process, "RUNNING")
        video.cpu.a.add(
            [
                video.cpu.a.rule(
                    live,
                    video.cpu.const(live, status_tag(process, "PAUSED")),
                    ahead=[video.cpu.paused],
                )
            ],
            [live, video.cpu.paused],
            tag=tag,
        )
    return status_tags


def hide_display(video: Framebuffer, modes: dict[str, str]) -> None:
    # Remove the original display only for an enabled snapshot. Everything
    # emitted above is deliberately excluded from this set.
    original = video.cpu.vis(
        video.cpu.lit,
        video.cpu.inp,
        video.cpu.used,
        video.cpu.raw,
        video.cpu.caret,
        video.cpu.outmark,
        video.cpu.terminal_output(video.dma),
        video.cpu.record_start,
        video.cpu.anchor,
        video.cpu.otherpc,
        video.cpu.sleep,
        video.cpu.paused,
        video.margin,
        video.storage(),
        video.cpu.limit,
        video.cpu.more_output,
    )
    hidden = video.cpu.g("debug.hidden")
    for start in range(0, len(original), 5000):
        chunk = original[start : start + 5000]
        erase = video.cpu.const(chunk, hidden)
        video.cpu.a.add(
            [
                video.cpu.a.rule(chunk, erase, back=[[*modes.values(), hidden]]),
            ],
            video.cpu.vis(chunk, modes, hidden),
            tag=VIEWS,
        )
