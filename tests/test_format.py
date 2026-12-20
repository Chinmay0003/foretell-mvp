from foretell import format as fmt


def test_numbers_and_units():
    assert fmt.num(1.0) == "1" and fmt.num(1.31857) == "1.3186" and fmt.num(None) == "—"
    assert fmt.unit(1.2, "m/s") == "1.2 m/s" and fmt.unit(2, None) == "2"
    assert fmt.metres(0.03143) == "0.031 m" and fmt.metres(1.35, 2) == "1.35 m"
    assert fmt.seconds(0.004) == "0.004 s" and fmt.seconds(12.3) == "12.3 s"


def test_dates():
    assert fmt.date_display("2026-12-20T12:00:00+00:00") == "2026-12-20 12:00 UTC"
    assert fmt.date_display("2026-12-20T17:30:00+05:30") == "2026-12-20 17:30 +0530"
    assert fmt.date_display(None) == "—"


def test_short_test_name():
    assert fmt.short_test_name("tests.test_braking::test_stop") == "test_braking::test_stop"
    assert fmt.short_test_name("FieldTest::Front") == "FieldTest::Front"
    assert fmt.short_test_name("plain") == "plain"


def test_evidence_change_line():
    ch = {"key": "test:tests.test_braking::x", "name": "tests.test_braking::x", "before": "pass", "after": "fail",
          "message": "stopping distance 1.467 m exceeds field 1.35 m"}
    assert fmt.evidence_change_line(ch) == "test_braking::x: pass → fail — stopping distance 1.467 m exceeds field 1.35 m"
    assert fmt.evidence_change_line(ch, short=False).startswith("tests.test_braking::x")
    new = {"key": "document:d#", "name": "d", "before": None, "after": "listed", "message": ""}
    assert fmt.evidence_change_line(new) == "d: new → listed"


def test_review_lines():
    moved = {"clause": "4.12", "before": "PASS", "after": "N/A", "before_reason": None,
             "after_reason": "EMC handled by supplier", "why": "moved to N/A"}
    assert fmt.review_line(moved) == '4.12 PASS → N/A (reason: "EMC handled by supplier") — needs safety review'
    edited = {"clause": "4.10", "before": "N/A", "after": "N/A", "before_reason": "No towing function",
              "after_reason": "Towing disabled", "why": "reason changed"}
    assert fmt.review_line(edited) == ('4.10 N/A: reason changed from "No towing function" to "Towing disabled" '
                                       "— needs safety review")
