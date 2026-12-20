import pytest

from foretell.junit import ResultsError, load_results, parse_file

PYTEST_XUNIT1 = """<?xml version="1.0" encoding="utf-8"?>
<testsuites name="pytest tests"><testsuite name="pytest" tests="4">
  <testcase classname="tests.test_braking" name="test_stop_inside_field[1.0]" file="tests/test_braking.py" line="12" time="0.004">
    <properties><property name="foretell_clause" value="4.2"/><property name="foretell_clause" value="4.8;trust=analytic"/></properties>
  </testcase>
  <testcase classname="tests.test_braking" name="test_stop_inside_field[1.3]" time="0.003">
    <failure message="AssertionError: stopping distance 1.467 m exceeds field 1.35 m&#10;assert 1.467 &lt;= 1.35">long traceback</failure>
  </testcase>
  <testcase classname="tests.test_fields" name="test_rear" time="0.001"><error message="">RuntimeError: fixture broke
more</error></testcase>
  <testcase classname="tests.test_fields" name="test_side" time="0"><skipped type="pytest.skip" message="no rear scanner"/></testcase>
</testsuite></testsuites>"""

GTEST = """<?xml version="1.0" encoding="UTF-8"?>
<testsuites tests="3" name="AllTests">
  <testsuite name="FieldTest" tests="3">
    <testcase name="FrontFieldCoversBand3" status="run" result="completed" time="0.001" classname="FieldTest"/>
    <testcase name="DISABLED_Rear" status="notrun" result="suppressed" time="0" classname="FieldTest"/>
    <testcase name="Side" status="run" result="skipped" time="0" classname="FieldTest"><skipped message="not wired"/></testcase>
  </testsuite>
</testsuites>"""

# ament/colcon rewrite gtest classnames to package.TestCase; launch_testing uses package.module.
COLCON = """<?xml version="1.0" encoding="UTF-8"?>
<testsuite name="safety_pkg" tests="2" failures="1">
  <testcase classname="safety_pkg.FieldTest" name="FrontField" time="0.01"/>
  <testcase classname="safety_pkg.test_modes_launch" name="test_manual_speed_limit" time="1.2">
    <failure message="manual speed 0.7 exceeds 0.5"/>
  </testcase>
</testsuite>"""

LAUNCH_TESTING_NO_CLASSNAME = """<testsuites><testsuite name="nav_launch_test">
  <testcase name="test_node_starts" time="2.0"/></testsuite></testsuites>"""


def write(tmp_path, name, text):
    p = tmp_path / name
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    return p


def by_name(results):
    return {r.name: r for r in results}


def test_pytest_outcomes_messages_and_properties(tmp_path):
    rs = by_name(parse_file(write(tmp_path, "a.xml", PYTEST_XUNIT1)))
    ok = rs["test_stop_inside_field[1.0]"]
    assert ok.id == "tests.test_braking::test_stop_inside_field[1.0]"
    assert ok.outcome == "passed" and ok.duration_s == 0.004 and ok.file == "tests/test_braking.py" and ok.line == 12
    assert ok.properties == (("foretell_clause", "4.2"), ("foretell_clause", "4.8;trust=analytic"))

    bad = rs["test_stop_inside_field[1.3]"]
    assert bad.outcome == "failed"
    assert bad.message == "AssertionError: stopping distance 1.467 m exceeds field 1.35 m"
    assert bad.details == "long traceback"

    err = rs["test_rear"]  # <error> counts as failed; message falls back to the text
    assert err.outcome == "failed" and err.message == "RuntimeError: fixture broke"

    skip = rs["test_side"]
    assert skip.outcome == "skipped" and skip.message == "no rear scanner"


def test_gtest(tmp_path):
    rs = by_name(parse_file(write(tmp_path, "g.xml", GTEST)))
    assert rs["FrontFieldCoversBand3"].outcome == "passed"
    assert rs["FrontFieldCoversBand3"].id == "FieldTest::FrontFieldCoversBand3"
    assert rs["DISABLED_Rear"].outcome == "skipped"
    assert rs["Side"].outcome == "skipped"


def test_colcon_single_testsuite_root(tmp_path):
    rs = by_name(parse_file(write(tmp_path, "c.xml", COLCON)))
    assert rs["FrontField"].id == "safety_pkg.FieldTest::FrontField"
    assert rs["test_manual_speed_limit"].outcome == "failed"
    assert rs["test_manual_speed_limit"].message == "manual speed 0.7 exceeds 0.5"


def test_missing_classname_uses_suite_name(tmp_path):
    (r,) = parse_file(write(tmp_path, "l.xml", LAUNCH_TESTING_NO_CLASSNAME))
    assert r.id == "nav_launch_test::test_node_starts"


def test_truncated_file_names_file(tmp_path):
    p = write(tmp_path, "build/r.xml", PYTEST_XUNIT1[:300])
    with pytest.raises(ResultsError, match=r"build/r\.xml: malformed or truncated"):
        load_results(["build/*.xml"], tmp_path, require=True)


def test_empty_file_is_unreadable(tmp_path):
    write(tmp_path, "r.xml", "")
    with pytest.raises(ResultsError, match="r.xml"):
        load_results(["*.xml"], tmp_path, require=False)


def test_not_junit(tmp_path):
    write(tmp_path, "r.xml", "<coverage/>")
    with pytest.raises(ResultsError, match="not a JUnit XML file"):
        load_results(["*.xml"], tmp_path, require=True)


def test_glob_matching_nothing_names_the_glob(tmp_path):
    with pytest.raises(ResultsError, match='no test results found for results glob "build/test_results/\\*\\*/\\*.xml"'):
        load_results(["build/test_results/**/*.xml"], tmp_path, require=True)


def test_glob_matching_nothing_is_warning_when_not_required(tmp_path):
    results, warnings = load_results(["out/*.xml"], tmp_path, require=False)
    assert results == [] and warnings == ['no test results found for results glob "out/*.xml"']


def test_recursive_globs_and_junit_file_recorded(tmp_path):
    write(tmp_path, "build/test_results/safety_pkg/gtest.xml", GTEST)
    write(tmp_path, "build/test_results/py/pytest.xml", PYTEST_XUNIT1)
    results, warnings = load_results(["build/test_results/**/*.xml"], tmp_path, require=True)
    assert len(results) == 7 and warnings == []
    assert {r.junit_file for r in results} == {"build/test_results/py/pytest.xml",
                                               "build/test_results/safety_pkg/gtest.xml"}
