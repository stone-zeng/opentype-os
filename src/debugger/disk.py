"""Display the writable VFS banks without changing their contents."""

from collections.abc import Callable

from src.display.framebuffer import Framebuffer
from src.font.color import Color

TAG = "ss03"


def capture(
    video: Framebuffer, mode: str, inks: dict[int, str], number: dict[str, str]
) -> dict[str, str]:
    """Capture each logical bank in physical order, including fragmented bodies.

    The bank-specific mark filter ignores every other bank and free pool cell.
    A deleted bank's zero first byte claims an empty marker, so stale header
    bytes cannot appear in the snapshot.
    """
    tty = video.terminal
    nulls_by_bank = {
        bank: [video.cpu.g(f"debug.disk.bank{bank}.null{i}") for i in range(8)]
        for bank in video.cpu.slots
    }
    mask = {
        i: video.cpu.sub(
            {
                glyph: nulls_by_bank[bank][i]
                for bank, slot in video.cpu.slots.items()
                for glyph in slot.values()
            }
        )
        for i in range(1, 8)
    }
    positions = {}
    # Logical offset, column within the half-screen and formatting role.
    fields = [(i, 3 + i, "name") for i in range(8)]
    fields += [(9, 11, "parent"), (10, 14, "type")]
    fields += [(video.cpu.BASE + i, 16 + i, "data") for i in range(7)]
    mappings = [{} for _ in fields]
    records = []
    for bank, slot in video.cpu.slots.items():
        side, row = divmod(bank, 16)
        col = side * 24
        places = [video.cpu.g(f"debug.disk.bank{bank}.field{i}") for i in range(len(fields))]
        parent_lo = video.cpu.g(f"debug.disk.bank{bank}.parentlo")
        empty = video.cpu.g(f"debug.disk.bank{bank}.empty")
        nulls = nulls_by_bank[bank]
        positions.update(
            {
                place: tty.cells[row, col + field[1]]
                for place, field in zip(places, fields, strict=True)
            }
        )
        positions[parent_lo] = tty.cells[row, col + 12]
        for index, (_, _, kind) in enumerate(fields):
            mapping = mappings[index]
            for n, glyph in slot.items():
                if index == 0 and n == 0:
                    mapping[glyph] = [empty]
                elif kind == "name" and n == 0:
                    mapping[glyph] = [nulls[index]]
                elif kind == "parent":
                    # The guest stores zero for root and 48+bank otherwise.
                    value = n - 48 if 48 < n < 48 + video.cpu.SLOTS else n
                    hi, lo = f"{value:02X}"
                    mapping[glyph] = [places[index], number[hi], parent_lo, number[lo]]
                elif kind == "type":
                    mapping[glyph] = [places[index], inks[ord("D" if n == 47 else "F")]]
                else:
                    mapping[glyph] = [places[index]] + ([inks[n]] if n else [])
        records.append((slot, places, parent_lo, empty, nulls))
    actions = [video.cpu.multi(mapping, tag=None) for mapping in mappings]
    # Boot puts the first byte of every bank in one contiguous directory.
    # Walk it once. The final bank's marker ends the chain before the rest
    # of the headers, even if every bank is occupied.
    first = video.cpu.vis(*video.cpu.slots.values())
    markers = [v for _, places, _, empty, _ in records for v in (places[0], empty)]
    video.cpu.a.add(
        [video.cpu.a.rule(first, actions[0], back=[[mode, *markers[:-2]]])],
        video.cpu.vis(mode, first, markers),
        tag=TAG,
    )
    for slot, places, parent_lo, empty, nulls in records:
        rules = []
        for index in range(1, len(fields)):
            gap = fields[index][0] - fields[index - 1][0] - 1
            previous = parent_lo if fields[index - 1][2] == "parent" else places[index - 1]
            if index == 8:
                previous = [previous, nulls[index - 1]]
            if index < 8:
                rules.append(video.cpu.a.rule(slot.values(), mask[index], back=[nulls[index - 1]]))
            rules.append(
                video.cpu.a.rule(
                    slot.values(), actions[index], back=[video.cpu.vals(slot)] * gap + [previous]
                )
            )
        video.cpu.a.add(rules, video.cpu.vis(mode, slot, places, nulls, parent_lo, empty), tag=TAG)
    return positions


def render(
    video: Framebuffer,
    state: dict[str, str],
    text: Callable[..., list[str]],
) -> list[str]:
    """Promote the captured marks to coordinates after the display is hidden."""
    video.cpu.sub(state, tag=TAG)
    labels = text(0, 0, "ID NAME    P  T DATA", Color.SEPARATOR)
    for bank in video.cpu.slots:
        side, row = divmod(bank, 16)
        labels += text(row, side * 24, f"{bank:02X}", Color.SEPARATOR)
    return labels
