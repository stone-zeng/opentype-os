"""Draw, persist, and render the two masters of a variable bitmap."""

import pytest
from fontTools.misc.roundTools import otRound

from tests.support.bitmap import encoded, first_row, pixel_ids, rows, variable
from tests.support.fonts import color_layers
from tests.support.terminal import shape, terminal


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


@pytest.mark.parametrize("changing", ["1", "2"])
@pytest.mark.parametrize(
    ("grid", "changed_index", "direction"),
    [
        (["3X......"], 1, 0),
        (["X3......"], 0, 1),
        (["3.......", "X......."], 8, 2),
        (["X.......", "3......."], 0, 3),
        (["3X3....."], 1, 0),  # left wins when both sides are shared
        ([".3......", "3X3.....", ".3......"], 9, 0),
    ],
)
def test_shared_neighbor_anchor_matches_inline_and_preview(
    machine, changing, grid, changed_index, direction
):
    grid = [row.replace("X", changing) for row in grid] + ["........"] * (8 - len(grid))
    payload = variable(*grid)
    setup = f"$write A {payload};axis wght 0 16 8;"
    expected = [272 if char == "3" else 256 for row in grid for char in row]
    expected[changed_index] = 272 + direction * 15 + 8
    assert pixel_ids(machine, setup + "cls;type A;") == expected
    assert pixel_ids(machine, setup + "show A;", "paint.tile") == expected


@pytest.mark.parametrize("changing", ["1", "2"])
def test_row_boundary_does_not_wrap_for_neighbor_search(machine, changing):
    payload = variable("......." + changing, "3.......")
    expected = [256] * 64
    expected[7], expected[8] = 264, 272
    assert pixel_ids(machine, f"$write A {payload};axis wght 0 16 8;cls;type A;") == expected


@pytest.mark.parametrize(("first", "last"), [("1", "2"), ("2", "1")])
def test_entire_glyph_stays_centered_if_changes_are_mixed(machine, first, last):
    payload = variable("3" + first + "......", *(["........"] * 6), "......3" + last)
    expected = [272, 264] + [256] * 60 + [272, 264]
    assert pixel_ids(machine, f"$write A {payload};axis wght 0 16 8;cls;type A;") == expected


def test_anchor_decision_is_per_glyph_in_alternating_output(machine):
    # A contains only a disappearing pixel, B only an appearing pixel.
    # Their changes must not disable anchoring merely because they are adjacent.
    a, b = variable("......31"), variable("23......")
    a_pixels = [256] * 6 + [272, 280] + [256] * 56
    b_pixels = [295, 272] + [256] * 62
    program = f"$write A {a};write B {b};axis wght 0 16 8;cls;type ABBA;"
    assert pixel_ids(machine, program) == a_pixels + b_pixels + b_pixels + a_pixels


@pytest.mark.parametrize(("a_row", "b_row"), [("3.......", "2......."), ("1.......", "3.......")])
def test_neighbor_search_stops_at_each_glyph(machine, a_row, b_row):
    # Column 0 in the last row of A and the first row of B are eight
    # cells apart in the stream but are never vertical neighbors.
    a, b = variable(*(["........"] * 7), a_row), variable(b_row)
    program = f"$write A {a};write B {b};axis wght 0 16 8;cls;type AB;"
    pixels = pixel_ids(machine, program)
    assert pixels[56] == (272 if a_row[0] == "3" else 264)
    assert pixels[64] == (272 if b_row[0] == "3" else 264)


@pytest.mark.parametrize("changing", ["1", "2"])
def test_anchored_pixels_keep_exact_master_endpoints(machine, changing):
    payload = variable("3" + changing + "......")
    program = f"$write A {payload};axis wght 0 16 0;cls;type A;axis wght 16;type A;"
    before, after = (272, 256) if changing == "1" else (256, 272)
    assert pixel_ids(machine, program) == ([272, before] + [256] * 62 + [272, after] + [256] * 62)


def test_master_pixel_outlines(fonts):
    for font in fonts:
        for prefix, size in (("paint.dot", 70), ("paint.tile", 1600), ("tty.ink.paint.dot", 70)):
            for level in range(1, 17):
                name = f"{prefix}{256 + level}"
                assert not font["gvar"].variations.get(name)
                glyph = font["glyf"][name]
                inset = size * (16 - level) / 32
                near, far = otRound(inset), otRound(size - inset)
                assert (glyph.xMin, glyph.yMin, glyph.xMax, glyph.yMax) == (near, near, far, far)
                assert font["hmtx"][name][0] == 0
                if "COLR" in font:
                    assert name not in color_layers(font)


def test_edge_pixels_touch_one_full_side_at_every_thickness(fonts):
    for font in fonts:
        for prefix, size in (("paint.dot", 70), ("paint.tile", 1600), ("tty.ink.paint.dot", 70)):
            for level in range(1, 16):
                width = otRound(size * level / 16)
                bounds = [
                    (0, 0, width, size),
                    (size - width, 0, size, size),
                    (0, size - width, size, size),
                    (0, 0, size, width),
                ]
                for direction, expected in enumerate(bounds):
                    name = f"{prefix}{272 + 15 * direction + level}"
                    glyph = font["glyf"][name]
                    assert (glyph.xMin, glyph.yMin, glyph.xMax, glyph.yMax) == expected
                    assert font["hmtx"][name][0] == 0
                    if "COLR" in font:
                        assert name not in color_layers(font)


def test_weight_preview_grows_into_the_counter(machine):
    # The two shoulders touch the top as well as the sides. All ten new
    # pixels should extend the side strokes horizontally at half weight.
    program = (
        "$axis wght 100 900 500;glyph A 182442427E424200;edit A;master 2;"
        "row 2 ..####..;row 3 .##..##.;row 4 .##..##.;row 6 .##..##.;row 7 .##..##.;"
        "save;cls;type A;show A;"
    )
    result = shape(machine, program)
    for prefix, size in (("tty.ink.paint.dot", 70), ("paint.tile", 1600)):
        pixels = [machine[0]["glyf"][g] for g, *_ in result if g.startswith(prefix)]
        assert len(pixels) == 64
        for row, left in ((1, 3), (2, 2), (3, 2), (5, 2), (6, 2)):
            for col, start in ((left, 0), (7 - left, size // 2)):
                cell = pixels[8 * row + col]
                assert (cell.xMin, cell.xMax) == (start, start + size // 2)
                assert (cell.yMin, cell.yMax) == (0, size)
