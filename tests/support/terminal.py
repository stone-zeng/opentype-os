"""Helpers for recovering positioned terminal cells."""

from collections import defaultdict

from tests.support.fonts import glyph_run, instance

PITCH = 600
LEADING = 1300
INK = "tty.ink."
A = "183C66667E666600"
B = "7C66667C66667C00"


def shape(machine, text, features=None):
    """Check both faces and keep absolute positions after advancing the pen."""
    tt, _, mono, color = machine

    run = glyph_run(mono, text, features)
    assert run == glyph_run(color, text, features)
    x = y = 0
    result = []
    for gid, _, advance, vertical, dx, dy in run:
        result.append((tt.getGlyphName(gid), x + dx, y + dy, advance, vertical))
        x += advance
        y += vertical
    return result


def replay(machine, text, position, features=None, step=65):
    """Shape an input prefix at a particular user instruction budget."""
    return shape(instance(machine, HIST=position, STEP=step), text, features)


def screen(machine, text):
    """Recover visible rows from the positioned text and bitmap marks."""
    rows = defaultdict(dict)
    bitmaps = defaultdict(list)
    for name, x, y, advance, y_advance in shape(machine, text):
        if not name.startswith(INK):
            continue
        source = name.removeprefix(INK)
        assert advance == y_advance == 0
        assert x % PITCH == y % LEADING == 0
        col, row = x // PITCH, -y // LEADING
        assert 0 <= col < 48 and 0 <= row < 16
        if source.startswith("bitmap"):
            index, value = map(int, source.removeprefix("bitmap").split("_"))
            bitmaps[row, col].append((index, value))
            rows[row][col] = "▣"
            continue
        if source == "dollar":
            char = "$"
        elif source == "greater":
            char = ">"
        elif source == "missingGlyph":
            char = "□"
        elif source.startswith("dout"):
            char = chr(int(source.removeprefix("dout").split(".")[0]))
        elif source in ("input_gap", "calc_gap"):
            char = " "
        else:
            prefix = next(
                p
                for p in (
                    "literal",
                    "command_",
                    "number_",
                    "calc_number_",
                    "filename_",
                    "write_filename_",
                    "text_",
                    "hex_digit",
                )
                if source.startswith(p)
            )
            char = chr(int(source.removeprefix(prefix)))
        assert col not in rows[row], (row, col, source, rows[row])
        rows[row][col] = char

    def row_text(row):
        if row not in rows:
            return ""
        return "".join(rows[row].get(col, " ") for col in range(max(rows[row]) + 1))

    return [row_text(row) for row in range(max(rows, default=-1) + 1)], bitmaps


def terminal(machine, program):
    """Represent each custom character by its bracketed hex bitmap."""
    tt, _, mono, color = machine
    result = glyph_run(mono, program, {"calt": False})
    assert result == glyph_run(color, program, {"calt": False})
    text = []
    parts = []
    for gid, _, advance, _, dx, dy in result:
        name = tt.getGlyphName(gid)
        assert name not in {"videoMargin", "more", "overrun", "watchdog", "full", "invalid"}
        if name.startswith("bitmap"):
            index, value = map(int, name.removeprefix("bitmap").split("_"))
            assert index == len(parts)
            assert (advance, dx, dy) == (600 if index == 15 else 0, 0, 0)
            parts.append(f"{value:X}")
            if index == 15:
                text.append("[" + "".join(parts) + "]")
                parts.clear()
        elif name.startswith("dout"):
            text.append(chr(int(name[4:].split(".")[0])))
        elif name.startswith("value"):
            text.append(f"{int(name[5:]):02X}")
        elif name == "missingGlyph":
            text.append("□")
        elif name == "separator":
            text.append(" | ")
    assert not parts
    return "".join(text)


def layout(machine, text, view):
    """Shape both faces and return the visible, positioned debugger cells."""
    return shape(machine, text, {view: True})


def debug_rows(machine, text, view):
    """Decode positioned character ink, rejecting overlapping debugger cells."""
    rows = {}
    for name, x, y, advance, y_advance in layout(machine, text, view):
        if not name.startswith("tty.ink.debug."):
            continue
        assert advance == y_advance == 0
        assert x % PITCH == y % LEADING == 0
        col, row = x // PITCH, -y // LEADING
        assert 0 <= col < 48 and 0 <= row < 16
        cells = rows.setdefault(row, {})
        assert col not in cells, (row, col, name)
        cells[col] = chr(int(name.rsplit(".", 1)[1]))
    return {
        row: "".join(cells.get(col, " ") for col in range(max(cells) + 1))
        for row, cells in rows.items()
    }
