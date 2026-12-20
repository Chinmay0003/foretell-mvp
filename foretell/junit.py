"""JUnit XML parsing for pytest, gtest, launch_testing and colcon output (stdlib only)."""

from __future__ import annotations

import glob as globmod
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path


HINT_NO_RESULTS = "did the test step run and write JUnit XML?"
HINT_UNREADABLE = "is the file complete? A test run that was stopped early can leave a truncated file."
HINT_NOT_JUNIT = "check that the results globs in foretell.yaml only match JUnit XML files."


class ResultsError(Exception):
    """Test results are missing or unreadable. The CLI maps this to exit code 2."""

    def __init__(self, message: str, hint: str | None = None):
        super().__init__(message)
        self.hint = hint


@dataclass(frozen=True)
class TestResult:
    id: str  # "classname::name"
    classname: str
    name: str
    outcome: str  # passed | failed | skipped
    message: str = ""  # first line of the failure/error/skip message
    details: str = ""  # full failure text
    duration_s: float | None = None
    file: str | None = None
    line: int | None = None
    properties: tuple[tuple[str, str], ...] = ()
    junit_file: str = ""

    __test__ = False  # keep pytest from collecting this class


def find_result_files(globs: list[str] | tuple[str, ...], root: str | Path) -> tuple[list[Path], list[str]]:
    """Expand the results globs relative to root. Returns (files, globs that matched nothing)."""
    root = Path(root)
    files: list[Path] = []
    empty: list[str] = []
    for pattern in globs:
        hits = sorted(globmod.glob(pattern, root_dir=root, recursive=True))
        hits = [h for h in hits if (root / h).is_file()]
        if not hits:
            empty.append(pattern)
        for h in hits:
            p = (root / h)
            if p not in files:
                files.append(p)
    return files, empty


def parse_file(path: str | Path, display_name: str | None = None) -> list[TestResult]:
    path = Path(path)
    shown = display_name or str(path)
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as e:
        raise ResultsError(f"cannot read test results file {shown}: malformed or truncated XML ({e})",
                           HINT_UNREADABLE) from None
    except OSError as e:
        raise ResultsError(f"cannot read test results file {shown}: {e}", HINT_UNREADABLE) from None
    if root.tag not in ("testsuites", "testsuite"):
        raise ResultsError(f"{shown} is not a JUnit XML file (root element <{root.tag}>)", HINT_NOT_JUNIT)

    results: list[TestResult] = []
    _walk(root, suite_name="", out=results, junit_file=shown)
    return results


def _walk(elem: ET.Element, suite_name: str, out: list[TestResult], junit_file: str) -> None:
    for child in elem:
        if child.tag == "testsuite":
            _walk(child, child.get("name", suite_name), out, junit_file)
        elif child.tag == "testcase":
            out.append(_testcase(child, suite_name, junit_file))


def _first_line(text: str | None) -> str:
    for line in (text or "").splitlines():
        if line.strip():
            return line.strip()[:300]
    return ""


def _testcase(tc: ET.Element, suite_name: str, junit_file: str) -> TestResult:
    name = tc.get("name", "")
    classname = tc.get("classname") or suite_name
    outcome, message, details = "passed", "", ""

    bad = tc.find("failure")
    if bad is None:
        bad = tc.find("error")
    skipped = tc.find("skipped")
    if bad is not None:
        outcome = "failed"
        details = (bad.text or "").strip()
        message = _first_line(bad.get("message")) or _first_line(details) or bad.tag
    elif skipped is not None or tc.get("status") == "notrun" or tc.get("result") in ("skipped", "suppressed"):
        # gtest marks disabled tests status="notrun", newer gtest uses result="skipped".
        outcome = "skipped"
        if skipped is not None:
            message = _first_line(skipped.get("message")) or _first_line(skipped.text)

    props = tuple(
        (p.get("name", ""), p.get("value", p.text or ""))
        for p in tc.findall("./properties/property")
    )
    try:
        duration = float(tc.get("time")) if tc.get("time") else None
    except ValueError:
        duration = None
    try:
        line = int(tc.get("line")) if tc.get("line") else None
    except ValueError:
        line = None

    test_id = f"{classname}::{name}" if classname else name
    return TestResult(id=test_id, classname=classname, name=name, outcome=outcome, message=message,
                      details=details, duration_s=duration, file=tc.get("file"), line=line,
                      properties=props, junit_file=junit_file)


def load_results(globs, root: str | Path, *, require: bool) -> tuple[list[TestResult], list[str]]:
    """Load every JUnit file matched by the globs.

    require=True: a glob that matches no files raises ResultsError (the test step may not have run).
    require=False: it is only a warning (projects with config checks and documents only).
    A malformed file always raises ResultsError.
    """
    root = Path(root)
    files, empty = find_result_files(globs, root)
    warnings: list[str] = []
    for pattern in empty:
        msg = f'no test results found for results glob "{pattern}"'
        if require:
            raise ResultsError(msg, HINT_NO_RESULTS)
        warnings.append(msg)
    results: list[TestResult] = []
    for f in files:
        try:
            shown = f.relative_to(root).as_posix()
        except ValueError:
            shown = str(f)
        results.extend(parse_file(f, shown))
    return results, warnings
