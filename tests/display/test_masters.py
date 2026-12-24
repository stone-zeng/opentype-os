"""Draw, persist, and render the two masters of a variable bitmap."""

import pytest

from tests.display.test_paint import encoded, rows
from tests.support.terminal import shape, terminal


def variable(first_row):
    return "!V00000" + encoded((0, 0, 0), rows(first_row))[7:]


def test_first_selection_clones_the_existing_bitmap(machine):
    program = "$new A;row 1 ##......;master 2;save;cat A;"
    assert terminal(machine, program) == "OK | " * 4 + variable("33......")


def test_edit_each_master_and_save_copy(machine):
    original = variable("132.....")
    changed = variable("133.....")
    program = (
        "$new A;row 1 ##......;master 2;clear 1 1;set 3 1;save;"
        "edit A;master 1;set 3 1;save B;cat A;cat B;"
    )
    assert terminal(machine, program) == "OK | " * 10 + f"{original} | {changed}"


def test_switching_master_changes_only_selected_plane(machine):
    program = "$new A;row 1 #.......;master 1;set 2 1;master 2;set 3 1;save;cat A;"
    assert terminal(machine, program) == "OK | " * 7 + variable("312.....")


@pytest.mark.parametrize(
    "command", ["master", "master 0", "master 3", "master -1", "master 1 2", "master 4294967297"]
)
def test_invalid_master_preserves_draft(machine, command):
    program = f"$new A;row 1 #.......;{command};save;cat A;"
    assert terminal(machine, program) == "OK | OK | ERR | OK | 8000000000000000"


def test_master_rejects_color_palette_and_requires_draft(machine):
    color = encoded((0, 224, 28), rows("123....."))
    program = "$master 1;new A;pal 0 224 28;row 1 123.....;master 2;save;cat A;"
    assert terminal(machine, program) == "ERR | OK | OK | OK | ERR | OK | " + color


def test_type_master_pixel_identities(machine):
    payload = variable("132.....")
    result = shape(machine, f"$write A {payload};cls;type A;")
    dots = [
        (name, x, y, advance, ya)
        for name, x, y, advance, ya in result
        if name.startswith("tty.ink.paint.dot")
    ]
    pixels = [272, 272, 256] + [256] * 61
    assert dots == [
        (f"tty.ink.paint.dot{color}", 1220 + 70 * (i % 8), -1300 + 560 - 70 * (i // 8), 0, 0)
        for i, color in enumerate(pixels)
    ]


@pytest.mark.parametrize("view", ["edit A", "show A"])
def test_preview_master_pixel_identities(machine, view):
    payload = variable("132.....")
    result = shape(machine, f"$write A {payload};{view};")
    tiles = [
        (name, x, y, advance, ya)
        for name, x, y, advance, ya in result
        if name.startswith("paint.tile")
    ]
    pixels = [272, 272, 256] + [256] * 61
    assert tiles == [
        (f"paint.tile{color}", 30000 + 1600 * (i % 8), -950 - 1600 * (i // 8), 0, 0)
        for i, color in enumerate(pixels)
    ]


def pixel_ids(machine, program, prefix="tty.ink.paint.dot"):
    return [
        int(name.removeprefix(prefix))
        for name, *_ in shape(machine, program)
        if name.startswith(prefix)
    ]


def first_row(first, second):
    return [first, 272, second] + [256] * 61


def test_axis_configuration_value_and_reset_snapshot_inline_output(machine):
    payload = variable("132.....")
    program = (
        f"$write A {payload};cls;type A;axis wght 100 900 400;type A;"
        "axis wght 500;type A;axis wght;type A;"
    )
    assert pixel_ids(machine, program) == (
        first_row(272, 256) + first_row(266, 262) + first_row(264, 264) + first_row(266, 262)
    )


def test_axis_value_changes_show_preview(machine):
    payload = variable("132.....")
    program = f"$write A {payload};axis wght 100 900 400;axis wght 500;show A;"
    assert pixel_ids(machine, program, "paint.tile") == first_row(264, 264)


def test_axis_rounds_half_step_up_and_handles_signed_extremes(machine):
    payload = variable("132.....")
    program = (
        f"$write A {payload};cls;axis wght 0 32 0;axis wght 1;type A;"
        "axis wght -32768 32767 0;axis wght -32768;type A;"
        "axis wght 32767;type A;"
    )
    assert pixel_ids(machine, program) == (
        first_row(271, 257) + first_row(272, 256) + first_row(256, 272)
    )


@pytest.mark.parametrize(
    "command",
    [
        "axis",
        "axis wght 0 100",
        "axis 0 1 0",
        "axis Wght 500",
        "axis wght -1",
        "axis wght 101",
        "axis wght 4294967296",
        "axis wght 0 8388608 0",
        "axis wght -8388609 0 0",
        "axis wght 0 0 0",
        "axis wght 5 4 4",
        "axis wght 0 10 11",
        "axis wght 0 100 50 extra",
        "axis wght 20 extra",
        "axis wg-t 0 1 0",
        "axis abc 0 1 0",
        "axis abcde 0 1 0",
    ],
)
def test_invalid_axis_commands_return_err(machine, command):
    assert terminal(machine, f"$axis wght 0 100 50;{command};") == "OK | ERR"


def test_axis_tags_are_case_sensitive_and_may_contain_digits(machine):
    assert terminal(machine, "$axis Wgt2 -10 10 0;axis Wgt2 10;axis wgt2 0;") == ("OK | OK | ERR")


def test_variable_axis_does_not_change_ordinary_color_glyphs(machine):
    a = variable("132.....")
    b = encoded((0, 224, 28), rows("123....."))
    ordinary = [0, 224, 28] + [256] * 61
    program = f"$write A {a};write B {b};cls;type AB;axis wght 0 16 8;type AB;"
    assert (
        pixel_ids(machine, program)
        == first_row(272, 256) + ordinary + first_row(264, 264) + ordinary
    )


def test_axis_preserves_directory_and_invalid_redefinition_keeps_old_settings(machine):
    program = (
        "$mkdir d;cd d;write A hi;axis GROW 0 100 50;axis GROW 100;"
        "axis TEMP 1 1 1;axis GROW;pwd;cat A;"
    )
    assert terminal(machine, program) == "OK | " * 5 + "ERR | OK | /d | hi"


def test_live_edits_preview_selected_master_until_explicit_show(machine):
    program = "$axis SIZE 0 10 5;new A;row 1 #.......;master 2;flip x;"
    assert pixel_ids(machine, program, "paint.tile") == [256] * 7 + [272] + [256] * 56
    assert (
        pixel_ids(machine, program + "show;", "paint.tile")
        == [264] + [256] * 6 + [264] + [256] * 56
    )
    assert pixel_ids(machine, program + "master 1;", "paint.tile") == [272] + [256] * 63


def test_axis_snapshot_survives_later_changes(machine):
    program = "$new A;master 2;set 1 1;save;axis TEST 0 100 25;show A;axis TEST 100;"
    assert pixel_ids(machine, program, "paint.tile") == [260] + [256] * 63


def test_axis_uses_its_full_signed_range_and_accepts_trailing_spaces(machine):
    text = "$axis SIZE -8388608 8388607 0;axis SIZE 8388607 ;axis SIZE ;"
    assert terminal(machine, text) == "OK | OK | OK"


def test_redefinition_replaces_the_only_axis(machine):
    text = "$axis size 1 9 3;axis MOOD -5 5 0;axis size 3;axis MOOD 5;"
    assert terminal(machine, text) == "OK | OK | ERR | OK"
