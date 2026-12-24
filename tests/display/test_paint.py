"""Edit colored bitmap files through the guest shell."""

import pytest

from tests.support.terminal import screen, shape, terminal

ALPHABET = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"


def encoded(palette, rows):
    """Independently encode palette and two 8 × 8 bit planes for disk."""
    assert len(palette) == 3 and len(rows) == 8 and all(len(row) == 8 for row in rows)
    values = {".": 0, "#": 1, "1": 1, "2": 2, "3": 3}
    planes = []
    for bit in (0, 1):
        nibbles = []
        for row in rows:
            for half in (row[:4], row[4:]):
                value = 0
                for char in half:
                    value = value * 2 + ((values[char] >> bit) & 1)
                nibbles.append(value)
        digits = []
        for i in range(0, 15, 3):
            a, b, c = nibbles[i : i + 3]
            digits.extend((ALPHABET[a * 4 + (b >> 2)], ALPHABET[c * 4 + (b & 3)]))
        digits.append(ALPHABET[nibbles[15]])
        planes.append("".join(digits))
    result = "!" + "".join(f"{color:02X}" for color in palette) + "".join(planes)
    assert len(result) == 29
    return result


def rows(first):
    return [first, *(["........"] * 7)]


def test_palette_row_and_saved_file(machine):
    payload = encoded((224, 252, 28), rows(".123#..."))
    program = "$new A;pal 224 252 28;row 1 .123#...;save;cat A;"
    assert terminal(machine, program) == "OK | " * 4 + payload


def test_edit_set_clear_and_save_copy(machine):
    original = encoded((224, 252, 28), rows(".123#..."))
    changed = encoded((224, 252, 28), rows(".11.#..."))
    program = f"$write A {original};edit A;set 3 1;clear 4 1;save B;cat A;cat B;"
    assert terminal(machine, program) == "OK | " * 5 + f"{original} | {changed}"


@pytest.mark.parametrize(
    ("command", "expected_rows"),
    [
        ("flip x", rows("...#321.")),
        ("flip y", ["........"] * 7 + [".123#..."]),
        ("shift 1 1", ["........", "..123#.."] + ["........"] * 6),
    ],
)
def test_transforms_apply_to_both_planes(machine, command, expected_rows):
    original = encoded((224, 252, 28), rows(".123#..."))
    expected = encoded((224, 252, 28), expected_rows)
    program = f"$write A {original};edit A;{command};save;cat A;"
    assert terminal(machine, program) == "OK | " * 4 + expected


def test_recolor_preserves_pixels(machine):
    original = encoded((224, 252, 28), rows(".123#..."))
    recolored = encoded((0, 1, 255), rows(".123#..."))
    program = f"$write A {original};edit A;pal 0 1 255;save;cat A;"
    assert terminal(machine, program) == "OK | " * 4 + recolored


@pytest.mark.parametrize("bad", ["row 1 .123x...", "row 1 .123...", "pal 1 2"])
def test_failed_edit_preserves_color_draft(machine, bad):
    original = encoded((224, 252, 28), rows(".123#..."))
    program = f"$write A {original};edit A;{bad};save;cat A;"
    assert terminal(machine, program) == "OK | OK | ERR | OK | " + original


def test_color_digits_require_palette(machine):
    program = "$new A;row 1 .123#...;save;cat A;"
    assert terminal(machine, program) == "OK | ERR | OK | 0000000000000000"


# Every row mixes transparent, black, and two other palette entries.
PATTERN = ["".join(".123"[(x + 3 * y) % 4] for x in range(8)) for y in range(8)]
COLORS = {".": 256, "1": 0, "2": 224, "3": 28}


def test_inline_pixels_have_colors_and_positions(machine):
    payload = encoded((0, 224, 28), PATTERN)
    program = f"$write A {payload};cls;type A;"
    result = shape(machine, program)
    assert any(name == "tty.cell.1.2" for name, *_ in result)
    positions = [name for name, *_ in result if name.startswith("tty.ink.paint.pos")]
    assert positions == [f"tty.ink.paint.pos{i}" for i in range(64)]
    dots = [
        (name, x, y, advance, ya)
        for name, x, y, advance, ya in result
        if name.startswith("tty.ink.paint.dot")
    ]
    assert dots == [
        (f"tty.ink.paint.dot{COLORS[PATTERN[y][x]]}", 1220 + 70 * x, -1300 + 560 - 70 * y, 0, 0)
        for y in range(8)
        for x in range(8)
    ]

    legacy = shape(machine, program, {"calt": False})
    glyphs = [(name, advance) for name, _, _, advance, _ in legacy if name.startswith("paint.")]
    expected = []
    for i in range(64):
        y, x = divmod(i, 8)
        expected.extend([(f"paint.pos{i}", 0), (f"paint.dot{COLORS[PATTERN[y][x]]}", 0)])
    expected.append(("paint.advance", 600))
    assert glyphs == expected


@pytest.mark.parametrize("view", ["edit A", "show A"])
def test_preview_pixels_have_colors_and_positions(machine, view):
    payload = encoded((0, 224, 28), PATTERN)
    result = shape(machine, f"$write A {payload};{view};")
    tiles = [
        (name, x, y, advance, ya)
        for name, x, y, advance, ya in result
        if name.startswith("paint.tile")
    ]
    assert tiles == [
        (f"paint.tile{COLORS[PATTERN[y][x]]}", 30000 + 1600 * x, -950 - 1600 * y, 0, 0)
        for y in range(8)
        for x in range(8)
    ]
    assert next(advance for name, _, _, advance, _ in result if name == "paint.width") == 12800


def test_inline_mixes_colored_glyph_and_escaped_letter(machine):
    payload = encoded((0, 224, 28), PATTERN)
    result = shape(machine, f"$write A {payload};cls;type A\\A A;")
    names = [name for name, *_ in result]
    assert names.count("tty.ink.paint.pos0") == 2
    assert names.count("tty.ink.dout65") == 1
    assert names.count("tty.ink.paint.dot0") == sum(row.count("1") for row in PATTERN) * 2
    assert names.count("tty.ink.paint.dot256") == sum(row.count(".") for row in PATTERN) * 2


@pytest.mark.parametrize("tail", ["cls;", "bye;"])
def test_clear_or_shutdown_removes_paint(machine, tail):
    payload = encoded((0, 224, 28), PATTERN)
    result = shape(machine, f"$write A {payload};type A;{tail}")
    assert not any(name.startswith(("paint.", "tty.ink.paint.")) for name, *_ in result)


def test_malformed_color_file_falls_back_to_literal(machine):
    payload = encoded((0, 224, 28), PATTERN)[:-1] + "!"
    program = f"$write A {payload};cls;type A;"
    assert screen(machine, program)[0] == ["$ type A", "> A", "$"]
    assert not any(
        name.startswith(("paint.", "tty.ink.paint.")) for name, *_ in shape(machine, program)
    )


def test_blank_color_draft_can_be_saved_eight_times(machine):
    program = "$new a;pal 224 252 28;save;" + "".join(f"save {name};" for name in "bcdefgh")
    assert terminal(machine, program) == "OK | " * 9 + "OK"
    visible = shape(machine, program)
    for bank in range(1, 9):
        prefix = f"disk{bank}_"
        content = "".join(
            chr(int(name[len(prefix) :])) for name, *_ in visible if name.startswith(prefix)
        )
        assert content[16:] == "!E0FC1C" + "A" * 22


def test_eight_color_glyphs_fit_in_the_shared_pool(machine):
    program = "$new a;pal 224 252 28;row 1 12312312;save;"
    program += "".join(f"save {name};" for name in "bcdefghi") + "ls;"
    assert terminal(machine, program) == "OK | " * 11 + "FULL | sh bf a b c d e f g h "


def test_recolored_copy_has_its_own_palette(machine):
    program = "$new A;pal 0 224 28;row 1 123.....;save;pal 3 31 255;save B;cls;type AB;"
    dots = [name for name, *_ in shape(machine, program) if name.startswith("tty.ink.paint.dot")]
    expected = [0, 224, 28] + [256] * 61 + [3, 31, 255] + [256] * 61
    assert dots == [f"tty.ink.paint.dot{n}" for n in expected]


def test_monochrome_import_and_reset(machine):
    program = "$glyph A 8000000000000000;edit A;pal 3 31 255;dump;new B;dump;"
    colored = encoded((3, 31, 255), rows("1......."))
    assert terminal(machine, program) == "OK | " * 3 + colored + " | OK | 0000000000000000"


def test_paint_palette_and_fallback(fonts):
    mono, color = fonts
    layers = color["COLR"].ColorLayers
    for prefix in ("paint.dot", "tty.ink.paint.dot", "paint.tile"):
        for n in range(256):
            name = f"{prefix}{n}"
            assert mono["glyf"][name].numberOfContours == 1
            assert layers[name][0].colorID == 7 + n
            assert color["glyf"][layers[name][0].name].numberOfContours == 1
        assert mono["glyf"][f"{prefix}256"].numberOfContours == 0
        assert f"{prefix}256" not in layers


@pytest.mark.parametrize("tail", ["cls;", "bye;", "vga 5 5;", "qr A;"])
def test_preview_can_be_replaced(machine, tail):
    result = shape(machine, "$new A;pal 0 224 28;row 1 .123....;show;" + tail)
    names = [name for name, *_ in result]
    assert not any(name.startswith("paint.") for name in names)
    if tail.startswith("qr"):
        assert "qr.fixed" in names
    elif tail.startswith("vga"):
        assert "videoMargin" in names
    else:
        assert "videoMargin" not in names


def test_child_process_can_copy_a_color_glyph(machine):
    # Unlike the shell, the child reads and writes from RAM after the disk.
    payload = encoded((0, 224, 28), PATTERN)
    program = f"$write A {payload};write B;" + r"write p []{\S]\vH;run p;cat B;"
    assert terminal(machine, program) == "OK | " * 3 + payload
