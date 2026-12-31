"""Helpers for recovering positioned terminal cells."""

from collections import defaultdict

from tests.support.fonts import Machine, glyph_run, instance

PITCH = 600
LEADING = 1300
INK = "tty.ink."
A = "183C66667E666600"
B = "7C66667C66667C00"


def shape(
    machine: Machine,
    text: str,
    features: dict[str, bool] | None = None,
) -> list[tuple[str, int, int, int, int]]:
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


def replay(
    machine: Machine,
    text: str,
    position: float,
    features: dict[str, bool] | None = None,
    step: int = 65,
) -> list[tuple[str, int, int, int, int]]:
    """Shape an input prefix at a particular user instruction budget."""
    return shape(instance(machine, HIST=position, STEP=step), text, features)


def screen(
    machine: Machine,
    text: str,
    features: dict[str, bool] | None = None,
    *,
    cols: int = 32,
    rows_limit: int = 24,
    y_offset: int = 0,
) -> tuple[list[str], dict[tuple[int, int], list[tuple[int, int]]]]:
    """Recover visible rows from the positioned text and bitmap marks."""
    rows = defaultdict(dict)
    bitmaps = defaultdict(list)
    for name, x, y, advance, y_advance in shape(machine, text, features):
        if not name.startswith(INK):
            continue
        source = name.removeprefix(INK)
        assert advance == y_advance == 0
        assert x % PITCH == (y - y_offset) % LEADING == 0
        col, row = x // PITCH, -(y - y_offset) // LEADING
        assert 0 <= col < cols and 0 <= row < rows_limit
        if source.startswith("bitmap"):
            index, value = map(int, source.removeprefix("bitmap").split("_"))
            bitmaps[row, col].append((index, value))
            rows[row][col] = "▣"
            continue
        if source in ("dollar", "prompt"):
            char = "$"
        elif source == "input_separator":
            char = ";"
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
                    "punctuation_",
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

    def row_text(row: int) -> str:
        if row not in rows:
            return ""
        return "".join(rows[row].get(col, " ") for col in range(max(rows[row]) + 1))

    return [row_text(row) for row in range(max(rows, default=-1) + 1)], bitmaps


def terminal(machine: Machine, program: str) -> str:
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


def layout(machine: Machine, text: str, view: str) -> list[tuple[str, int, int, int, int]]:
    """Shape both faces and return the visible, positioned debugger cells."""
    return shape(machine, text, {view: True})


def debug_rows(machine: Machine, text: str, view: str) -> dict[int, str]:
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
