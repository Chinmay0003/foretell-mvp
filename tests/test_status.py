"""One test per status rule (spec §3.3), plus edge cases."""

from foretell.engine import (
    DOC, EXCEPTION, FAIL, GAP, NA, NEEDS_HARDWARE, PASS, EvidenceResult, clause_status,
)


def tst(outcome="pass", trust="sim_only", name="tests.t::a"):
    return EvidenceResult(key=f"test:{name}", kind="test", name=name, outcome=outcome, trust=trust)


def check(outcome="pass", kind="max_param", trust="config"):
    return EvidenceResult(key=f"{kind}:f", kind=kind, name=kind, outcome=outcome, trust=trust)


def doc():
    return EvidenceResult(key="document:d.md#", kind="document", name="d.md", outcome="listed")


def no_match(pattern="test_x::*"):
    return EvidenceResult(key=f"pattern:{pattern}", kind="test", name=pattern, outcome="no_match", trust="sim_only")


# ---------------------------------------------------------------- one per status


def test_status_na():
    assert clause_status(False, None, "hardware", []) == (NA, [])


def test_status_fail():
    status, _ = clause_status(True, None, "sim", [tst("pass"), tst("fail", name="tests.t::b")])
    assert status == FAIL


def test_status_exception():
    assert clause_status(True, "Handled by integrator", "document", []) == (EXCEPTION, [])


def test_status_gap():
    assert clause_status(True, None, "hardware", []) == (GAP, ["no evidence linked"])


def test_status_doc():
    assert clause_status(True, None, "document", [doc()]) == (DOC, [])


def test_status_needs_hardware():
    assert clause_status(True, None, "sim", [tst("pass", "sim_only")]) == (NEEDS_HARDWARE, ["needs hardware witness test"])


def test_status_pass():
    assert clause_status(True, None, "config", [check("pass")]) == (PASS, [])


# ---------------------------------------------------------------- FAIL edge cases


def test_failing_check_fails():
    assert clause_status(True, None, "config", [check("fail")])[0] == FAIL


def test_exception_never_hides_failing_test():
    status, notes = clause_status(True, "Integrator handles it", "sim", [tst("fail")])
    assert status == FAIL and notes == ["clause declared as exception; linked test failed"]


def test_exception_with_failing_check_note():
    status, notes = clause_status(True, "x", "sim", [check("fail", "speed_field_bands", "analytic")])
    assert status == FAIL and notes == ["clause declared as exception; linked check failed"]


def test_exception_with_passing_evidence_stays_exception():
    assert clause_status(True, "x", "sim", [tst("pass")])[0] == EXCEPTION


def test_fail_beats_document():
    assert clause_status(True, None, "document", [doc(), tst("fail")])[0] == FAIL


# ---------------------------------------------------------------- GAP edge cases


def test_gap_pattern_matched_no_tests():
    status, notes = clause_status(True, None, "sim", [no_match("test_fields::*")])
    assert status == GAP and notes == ["pattern matched no tests: test_fields::*"]


def test_gap_all_linked_tests_skipped():
    status, notes = clause_status(True, None, "sim", [tst("skipped"), tst("skipped", name="tests.t::b")])
    assert status == GAP and notes == ["all linked tests skipped"]


def test_gap_no_match_plus_skipped():
    status, notes = clause_status(True, None, "sim", [no_match(), tst("skipped")])
    assert status == GAP and notes == ["pattern matched no tests: test_x::*", "all linked tests skipped"]


def test_no_match_warning_kept_when_other_evidence_passes():
    status, notes = clause_status(True, None, "config", [no_match(), check("pass")])
    assert status == PASS and notes == ["pattern matched no tests: test_x::*"]


def test_some_skipped_some_passed_is_not_gap():
    assert clause_status(True, None, "config", [tst("skipped"), tst("pass", "hardware_witnessed", "t::b")])[0] == PASS


def test_skipped_tests_plus_document_is_doc():
    status, notes = clause_status(True, None, "document", [tst("skipped"), doc()])
    assert status == DOC and notes == ["all linked tests skipped"]


# ---------------------------------------------------------------- NEEDS_HARDWARE / PASS edge cases


def test_sim_only_plus_analytic_on_sim_route():
    ev = [tst("pass", "sim_only"), check("pass", "speed_field_bands", "analytic")]
    assert clause_status(True, None, "sim", ev)[0] == NEEDS_HARDWARE


def test_analytic_alone_never_passes_even_off_sim_route():
    for route in ("config", "hardware", "document"):
        assert clause_status(True, None, route, [check("pass", "speed_field_bands", "analytic")])[0] == NEEDS_HARDWARE


def test_sim_only_on_non_sim_route_passes():
    assert clause_status(True, None, "config", [tst("pass", "sim_only")])[0] == PASS


def test_sim_and_analytic_mix_on_non_sim_route_passes():
    ev = [tst("pass", "sim_only"), check("pass", "speed_field_bands", "analytic")]
    assert clause_status(True, None, "hardware", ev)[0] == PASS


def test_hardware_witnessed_makes_sim_route_pass():
    ev = [tst("pass", "sim_only"), tst("pass", "hardware_witnessed", "tests.hw::stop")]
    assert clause_status(True, None, "sim", ev)[0] == PASS


def test_config_evidence_does_not_pass_sim_route():
    # r10: a sim-route clause needs a hardware witness test to PASS; config evidence isn't one.
    assert clause_status(True, None, "sim", [tst("pass", "sim_only"), check("pass")])[0] == NEEDS_HARDWARE
    assert clause_status(True, None, "sim", [tst("pass", "config")])[0] == NEEDS_HARDWARE
    assert clause_status(True, None, "sim", [check("pass")]) == (NEEDS_HARDWARE, ["needs hardware witness test"])


def test_config_route_passes_on_config_evidence():
    assert clause_status(True, None, "config", [check("pass")])[0] == PASS
    assert clause_status(True, None, "config", [check("pass"), check("pass", "speed_field_bands", "analytic")])[0] == PASS


def test_hardware_witnessed_alone_passes_sim_route():
    assert clause_status(True, None, "sim", [tst("pass", "hardware_witnessed")])[0] == PASS


def test_document_ignored_for_needs_hardware():
    assert clause_status(True, None, "sim", [tst("pass", "sim_only"), doc()])[0] == NEEDS_HARDWARE


def missing_doc(path="docs/x.pdf"):
    return EvidenceResult(key=f"document:{path}#", kind="document", name=path, outcome="missing",
                          message=f"listed document not found: {path}")


def test_missing_document_is_gap():
    status, notes = clause_status(True, None, "document", [missing_doc()])
    assert status == GAP and notes == ["listed document not found: docs/x.pdf"]


def test_missing_document_plus_existing_document_is_doc():
    status, notes = clause_status(True, None, "document", [missing_doc(), doc()])
    assert status == DOC and notes == ["listed document not found: docs/x.pdf"]
