import json

from foretell.engine import (
    SCHEMA_VERSION, ClauseResult, EvidenceResult, Report, diff, is_regression, load_baseline,
)


def row(cid, status, *evidence, parent=None):
    return ClauseResult(id=cid, catalogue_id=parent or cid, topic="t", route="sim", status=status,
                        own_status=status, evidence=list(evidence))


def ev(key, outcome, message=""):
    return EvidenceResult(key=key, kind="test", name=key.split(":", 1)[1], outcome=outcome, message=message)


def report(*rows):
    return Report(standard_key="iso3691_4_2023", standard_name="ISO 3691-4:2023", robot={}, block_on=["fail"],
                  clauses=list(rows))


def as_baseline(r):
    return json.loads(json.dumps(r.to_dict()))


def test_no_changes():
    r = report(row("4.2", "PASS", ev("test:a", "pass")))
    assert diff(as_baseline(r), r) == []


def test_status_change_with_evidence_changes():
    old = report(row("4.2", "NEEDS_HARDWARE", ev("test:a", "pass"), ev("test:b", "pass")))
    new = report(row("4.2", "FAIL", ev("test:a", "fail", "boom"), ev("test:b", "pass")))
    (c,) = diff(as_baseline(old), new)
    assert (c.clause_id, c.before, c.after, c.regression) == ("4.2", "NEEDS_HARDWARE", "FAIL", True)
    assert [(e.key, e.before, e.after, e.message) for e in c.evidence_changes] == [("test:a", "pass", "fail", "boom")]


def test_evidence_added_and_removed():
    old = report(row("4.8", "GAP", ev("pattern:x", "no_match")))
    new = report(row("4.8", "NEEDS_HARDWARE", ev("test:y", "pass")))
    (c,) = diff(as_baseline(old), new)
    assert [(e.key, e.before, e.after) for e in c.evidence_changes] == [("pattern:x", "no_match", None), ("test:y", None, "pass")]
    assert c.regression is False


def test_evidence_change_without_status_change_not_listed():
    old = report(row("4.2", "FAIL", ev("test:a", "fail"), ev("test:b", "pass")))
    new = report(row("4.2", "FAIL", ev("test:a", "fail"), ev("test:b", "fail")))
    assert diff(as_baseline(old), new) == []


def test_new_and_removed_rows():
    old = report(row("4.9", "PASS"), row("4.9.4", "EXCEPTION", parent="4.9"))
    new = report(row("4.9", "PASS"), row("4.8.2", "FAIL", parent="4.8"))
    changes = {c.clause_id: c for c in diff(as_baseline(old), new)}
    assert (changes["4.8.2"].before, changes["4.8.2"].after, changes["4.8.2"].regression) == (None, "FAIL", True)
    assert (changes["4.9.4"].before, changes["4.9.4"].after, changes["4.9.4"].regression) == ("EXCEPTION", None, False)
    assert changes["4.9.4"].catalogue_id == "4.9"


def test_regression_rules():
    assert is_regression("PASS", "FAIL")
    assert is_regression("NEEDS_HARDWARE", "FAIL")
    assert is_regression("PASS", "NEEDS_HARDWARE")
    assert is_regression("N/A", "GAP")
    assert not is_regression("FAIL", "PASS")
    assert not is_regression("EXCEPTION", "PASS")
    assert not is_regression("PASS", "EXCEPTION")
    assert not is_regression(None, "GAP")
    assert is_regression(None, "FAIL")
    assert not is_regression("FAIL", None)


def test_load_baseline(tmp_path):
    missing, w = load_baseline(tmp_path / ".foretell/baseline.json")
    assert missing is None and "no baseline" in w
    p = tmp_path / "b.json"
    p.write_text("{not json")
    assert load_baseline(p)[0] is None and "unreadable" in load_baseline(p)[1]
    p.write_text(json.dumps({"schema_version": 99, "clauses": []}))
    assert "unsupported format" in load_baseline(p)[1]
    p.write_text(json.dumps({"schema_version": SCHEMA_VERSION, "clauses": []}))
    assert load_baseline(p) == ({"schema_version": SCHEMA_VERSION, "clauses": []}, None)


# ---------------------------------------------------------------- needs review (applicability changes)

from foretell.engine import applicability_changes  # noqa: E402


def na_row(cid, status, reason=None, exception=None):
    r = row(cid, status)
    r.reason, r.exception = reason, exception
    r.applies = status != "N/A"
    return r


def review(old, new):
    return [(i.clause_id, i.before, i.after, i.before_reason, i.after_reason, i.why)
            for i in applicability_changes(as_baseline(old), new)]


def test_fail_to_na_needs_review_but_is_not_a_regression():
    old = report(na_row("4.12", "FAIL"))
    new = report(na_row("4.12", "N/A", reason="EMC handled by supplier"))
    assert review(old, new) == [("4.12", "FAIL", "N/A", None, "EMC handled by supplier", "moved to N/A")]
    (c,) = diff(as_baseline(old), new)
    assert c.regression is False


def test_fail_to_exception_needs_review():
    old = report(na_row("A", "FAIL"))
    new = report(na_row("A", "EXCEPTION", exception="Integrator"))
    assert review(old, new) == [("A", "FAIL", "EXCEPTION", None, "Integrator", "moved to EXCEPTION")]


def test_na_to_pass_not_in_review():
    old = report(na_row("4.10", "N/A", reason="No towing function"))
    new = report(na_row("4.10", "PASS"))
    assert review(old, new) == []


def test_reason_text_change_needs_review():
    old = report(na_row("4.10", "N/A", reason="No towing function"))
    new = report(na_row("4.10", "N/A", reason="Towing disabled in firmware"))
    assert review(old, new) == [("4.10", "N/A", "N/A", "No towing function", "Towing disabled in firmware", "reason changed")]


def test_unchanged_na_and_new_exception_row():
    old = report(na_row("4.10", "N/A", reason="No towing function"))
    new = report(na_row("4.10", "N/A", reason="No towing function"),
                 na_row("4.9.4", "EXCEPTION", exception="Site risk assessment"))
    assert review(old, new) == [("4.9.4", None, "EXCEPTION", None, "Site risk assessment", "moved to EXCEPTION")]
