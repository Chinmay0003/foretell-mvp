import pytest

from foretell.engine import DOC, EXCEPTION, FAIL, GAP, NA, NEEDS_HARDWARE, PASS, rollup


@pytest.mark.parametrize("statuses,expected", [
    ([PASS, FAIL], FAIL),
    ([GAP, NEEDS_HARDWARE], GAP),
    ([PASS, NEEDS_HARDWARE], NEEDS_HARDWARE),
    ([PASS, DOC], DOC),
    ([PASS, EXCEPTION], PASS),       # an excepted sub-clause doesn't hide the parent's own result
    ([EXCEPTION, NA], EXCEPTION),
    ([NA], NA),
    ([EXCEPTION, FAIL, PASS], FAIL),
])
def test_rollup_worst_wins(statuses, expected):
    assert rollup(statuses) == expected
