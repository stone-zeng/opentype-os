"""Exercise user-defined type through the two compiled fonts."""

import pytest
import test_framebuffer as fb

machine = fb.machine

A = "183C66667E666600"
B = "7C66667C66667C00"


def terminal(machine, program):
    """Represent each custom character by its bracketed hex bitmap."""
    tt, _, mono, color = machine
    result = fb.shape(mono, program)
    assert result == fb.shape(color, program)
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
        elif name == "separator":
            text.append(" | ")
    assert not parts
    return "".join(text)


def test_mixed_text(machine):
    program = f"~glyph A {A};glyph B {B.lower()};type ABBA a!;cat B;"
    assert terminal(machine, program) == f"OK | OK | [{A}][{B}][{B}][{A}] a! | {B.lower()}"


def test_repeat_and_fallback(machine):
    assert terminal(machine, "~type Hello world!;") == "Hello world!"
    assert terminal(machine, f"~glyph A {A};type AAAAAAAA;") == "OK | " + f"[{A}]" * 8


@pytest.mark.parametrize("start", ["run", "exec"])
def test_terminal_transfer_from_user_program(machine, start):
    # Select disk bank 1 and send it directly to the terminal.
    program = rf"~glyph A {A};write p []\TH;{start} p;"
    assert terminal(machine, program) == f"OK | OK | [{A}]"


def test_half_row_outlines(machine):
    """Recover each four-pixel mask, including the empty fragment."""
    for font in machine[:2]:
        glyf = font["glyf"]
        for index in range(16):
            x = 20 + (index % 2) * 4 * 70
            y = (8 - index // 2) * 70
            for value in range(16):
                name = f"bitmap{index}_{value}"
                coords, ends, _ = glyf[name].getCoordinates(glyf)
                mask = start = 0
                for end in ends:
                    points = coords[start : end + 1]
                    start = end + 1
                    left, right = min(points)[0], max(points)[0]
                    assert set(points) == {(u, v) for u in (left, right) for v in (y, y + 70)}
                    assert x <= left < right <= x + 4 * 70
                    assert (left - x) % 70 == (right - x) % 70 == 0
                    for u in range(left, right, 70):
                        mask |= 8 >> ((u - x) // 70)
                assert mask == value, name
                if value:
                    assert font["hmtx"][name][1] == min(coords)[0]


def test_redefinition_takes_effect_at_print_time(machine):
    program = f"~glyph A {A};type A;glyph A {B};type A;rm A;type A;"
    assert terminal(machine, program) == f"OK | [{A}] | OK | [{B}] | OK | A"


def test_current_directory_and_all_file_slots(machine):
    program = f"~glyph A {A};mkdir d;cd d;type A;glyph A {B};type A;cd /;type A;"
    assert terminal(machine, program) == f"OK | OK | OK | A | OK | [{B}] | OK | [{A}]"


@pytest.mark.parametrize("bad", [A[:-1], A + "0", A[:-1] + "G", "0000 00000000000"])
def test_invalid_glyph_preserves_file(machine, bad):
    program = f"~glyph A {A};glyph A {bad};cat A;"
    assert terminal(machine, program) == f"OK | ERR | {A}"


def test_only_one_character_per_file(machine):
    program = f"~glyph AB {A};write AB {B};write A hello;type AB;"
    assert terminal(machine, program) == "ERR | OK | OK | AB"


def test_type_checks_ordinary_file_contents(machine):
    program = f"~write A {A}0;write B {B[:-1]}Z;write C 0000000000000000;type ABC;"
    assert terminal(machine, program) == "OK | OK | OK | AB[0000000000000000]"


def test_show_reads_saved_bitmap(machine):
    digits = fb.BITMAP.hex()
    program = f"~glyph A {digits};show A;cat A;"
    text, *_ = fb.run(machine, program, expected_frame=lambda x, y: fb.bit(x // 32, y // 32))
    assert text == f"OK | OK | {digits}"


def test_bad_preview_leaves_display_off(machine):
    assert terminal(machine, "~show A;write A hello;show A;") == "NOT FOUND | OK | ERR"
