"""Exercise directory-scoped glyph substitutions through the real shell and fonts."""

import pytest

from tests.support.bitmap import encoded, first_row, pixel_ids, rows, variable
from tests.support.fonts import Machine
from tests.support.terminal import A, B, replay, screen, shape, terminal


def test_longest_match_nonoverlap_scan(machine: Machine):
    program = "$liga fi X;liga ffi Y;liga ff Z;type ffifi;liga aa Q;type aaa;"
    assert terminal(machine, program) == "OK | OK | OK | YX | OK | Qa"


def test_punct_max_source_length(machine: Machine):
    program = "$liga !? P;liga abcdefg Q;type !?abcdefg;"
    assert terminal(machine, program) == "OK | OK | PQ"


def test_escape_bypasses_existing_glyph(machine: Machine):
    program = rf"$liga fi X;glyph f {A};type fi \fi f\i;"
    assert terminal(machine, program) == f"OK | OK | X fi [{A}]i"


def test_rule_replacement_and_removal(machine: Machine):
    program = "$liga fi X;type fi;liga fi Y;type fi;rm @fi;type fi;"
    assert terminal(machine, program) == "OK | X | OK | Y | OK | fi"


@pytest.mark.parametrize(
    "bad", ["liga f X", "liga abcdefgh X", "liga f/ X", r"liga f\\i X", "liga fi AB", "liga fi"]
)
def test_bad_rule_change_existing_rule(machine: Machine, bad: str):
    assert terminal(machine, f"$liga fi X;{bad};type fi;") == "OK | ERR | X"


def test_rules_follow_current_directory(machine: Machine):
    program = "$liga fi X;mkdir d;cd d;type fi;liga fi Y;type fi;cd /;type fi;"
    assert terminal(machine, program) == "OK | OK | OK | fi | OK | Y | OK | X"


def test_target_resolved_after_changes(machine: Machine):
    program = f"$liga fi F;type fi;glyph F {A};type fi;glyph F {B};type fi;rm F;type fi;"
    assert terminal(machine, program) == f"OK | F | OK | [{A}] | OK | [{B}] | OK | F"


def test_resolved_target_ligatures(machine: Machine):
    program = "$liga ab X;liga Xc Y;type abc;"
    assert terminal(machine, program) == "OK | OK | Xc"


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (encoded((0, 224, 28), rows("123.....")), [0, 224, 28] + [256] * 61),
        (variable("132....."), [272, 272, 256] + [256] * 61),
    ],
)
def test_rule_target_or_variable_bitmap(machine: Machine, payload: str, expected: list[int]):
    program = f"$liga fi F;write F {payload};cls;type fi;"
    names = [name for name, *_ in shape(machine, program) if name.startswith("tty.ink.paint.dot")]
    assert names == [f"tty.ink.paint.dot{value}" for value in expected]


def test_cls_keeps_history_replays_them(machine: Machine):
    text = "$liga fi X;type fi;cls;type fi;"
    assert screen(machine, text)[0] == ["$ type fi", "> X", "$"]
    for position, end in enumerate([1] + [i + 1 for i, char in enumerate(text) if char == ";"]):
        assert replay(machine, text, position) == shape(machine, text[:end])


def test_salt_and_ligature_precedence(machine: Machine):
    program = "$salt f A;liga fi B;liga ffi C;type f fi ffi;rm @ffi;type f fi ffi;"
    assert terminal(machine, program) == "OK | OK | OK | A B C | OK | A B AB"


def test_repeated_subs_shaping_budget(machine: Machine):
    assert terminal(machine, "$salt a A;type " + "a" * 34 + ";") == "OK | " + "A" * 34
    assert terminal(machine, "$liga -> R;type " + "->" * 17 + ";") == "OK | " + "R" * 17


def test_rules_capture_axis_value(machine: Machine):
    payload = variable("132.....")
    program = (
        f"$write H {payload};axis wght 100 900 100;salt h H;liga hh H;cls;"
        "type 100 hhh;axis wght 500;type 500 hhh;axis wght 900;type 900 hhh;show H;"
    )
    # Each hhh yields the ligature followed by the alternate at the same weight.
    assert pixel_ids(machine, program) == (
        first_row(272, 256) * 2 + first_row(264, 264) * 2 + first_row(256, 272) * 2
    )


def test_salt_nonrecursive_bypasses_it(machine: Machine):
    program = r"$salt a b;salt b c;type a \a b;"
    assert terminal(machine, program) == "OK | OK | b a c"


@pytest.mark.parametrize("bad", ["salt ab A", "salt a AB", "salt a", "salt / A", r"salt \\ A"])
def test_bad_salt_keeps_existing_alias(machine: Machine, bad: str):
    assert terminal(machine, f"$salt a A;{bad};type a;") == "OK | ERR | A"


def test_malformed_alias_file_is_ignored(machine: Machine):
    program = "$write @a XX;type a;salt a A;type a;write @a;type a;"
    assert terminal(machine, program) == "OK | a | OK | A | OK | a"


def test_rules_regular_do_not_win(machine: Machine):
    program = "$salt f F;cat @f;write @fi  ;type fi;write @fi X;type fi;echo fi;"
    assert terminal(machine, program) == "OK | F | OK | Fi | OK | X | fi"


def test_rule_after_the_first_six_files(machine: Machine):
    program = "$" + "".join(f"write {i};" for i in range(6)) + "liga abcdefg X;type abcdefg;"
    assert terminal(machine, program) == "OK | " * 7 + "X"
