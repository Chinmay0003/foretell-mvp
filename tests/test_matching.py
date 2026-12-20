import pytest

from foretell.engine import matches, parse_marker


@pytest.mark.parametrize("pattern,test_id", [
    ("test_braking::test_stop_inside_field*", "tests.test_braking::test_stop_inside_field[1.0]"),
    ("test_braking::test_stop_inside_field*", "test_braking::test_stop_inside_field"),
    ("tests.test_braking::*", "tests.test_braking::test_x"),
    ("test_fields::*", "tests.unit.test_fields::test_rear"),
    ("FieldTest::*", "FieldTest::FrontField"),                  # gtest
    ("FieldTest::*", "safety_pkg.FieldTest::FrontField"),       # colcon / ament
    ("safety_pkg.*::Front*", "safety_pkg.FieldTest::FrontField"),
    ("test_modes_launch::test_manual*", "safety_pkg.test_modes_launch::test_manual_speed_limit"),
])
def test_matches(pattern, test_id):
    assert matches(pattern, test_id)


@pytest.mark.parametrize("pattern,test_id", [
    ("test_braking::*", "tests.test_braking_extra::test_x"),    # no partial module match
    ("braking::*", "tests.test_braking::test_x"),
    ("FieldTest::Front", "safety_pkg.FieldTest::FrontField"),
    ("test_fields::*", "test_fields"),
    ("Test_Fields::*", "tests.test_fields::test_rear"),          # case-sensitive
])
def test_does_not_match(pattern, test_id):
    assert not matches(pattern, test_id)


def test_parse_marker():
    assert parse_marker("4.8") == ("4.8", None, None)
    assert parse_marker("4.9.4;trust=analytic") == ("4.9.4", "analytic", None)
    assert "unknown trust" in parse_marker("4.8;trust=witnessed")[2]
    assert "not a clause id" in parse_marker("four")[2]
    assert "unknown marker option" in parse_marker("4.8;level=2")[2]
