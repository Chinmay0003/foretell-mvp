import pytest

from foretell.junit import parse_file

TESTS = """
import pytest

@pytest.mark.clause("4.2", "4.8")
def test_braking():
    pass

@pytest.mark.clause("4.9", trust="analytic")
@pytest.mark.clause("4.9.4")
def test_modes():
    assert False, "manual speed too high"

def test_unlinked():
    pass
"""


@pytest.mark.parametrize("family", ["xunit1", "xunit2"])
def test_marker_written_as_junit_property(pytester, family):
    pytester.makepyfile(test_amr=TESTS)
    xml = pytester.path / "out.xml"
    result = pytester.runpytest(f"--junitxml={xml}", "-o", f"junit_family={family}")
    result.assert_outcomes(passed=2, failed=1)
    props = {r.name: [v for k, v in r.properties if k == "foretell_clause"] for r in parse_file(xml)}
    assert props["test_braking"] == ["4.2", "4.8"]
    assert sorted(props["test_modes"]) == ["4.9.4", "4.9;trust=analytic"]
    assert props["test_unlinked"] == []


def test_marker_registered_no_unknown_mark_warning(pytester):
    pytester.makepyfile(test_amr=TESTS)
    result = pytester.runpytest("--strict-markers")
    result.assert_outcomes(passed=2, failed=1)
