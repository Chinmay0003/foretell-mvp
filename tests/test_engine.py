import json

import pytest

from foretell.config import load_config
from foretell.engine import evaluate
from foretell.junit import ResultsError

from amr_repo import GIT, NOW, junit, make_repo, run, team_cases


def rows(report):
    return {c.id: c for c in report.clauses}


def test_baseline_at_1_0(tmp_path):
    report = run(make_repo(tmp_path))
    r = rows(report)
    assert r["4.2"].status == "NEEDS_HARDWARE"
    assert r["4.8"].status == "NEEDS_HARDWARE"
    assert r["4.3"].status == "PASS"
    assert r["4.9"].status == "NEEDS_HARDWARE"   # marker-only, trust=config: sim route needs a witness test (r10)
    assert r["4.10"].status == "N/A" and r["4.10"].reason == "No towing function"
    assert r["A"].status == "EXCEPTION"
    assert r["6"].status == "DOC"
    assert r["4.4"].status == "GAP" and r["4.4"].notes == ["no evidence linked"]
    assert report.exit_code == 0
    assert report.counts["FAIL"] == 0
    assert report.declared_exceptions == ["A"]
    assert sum(report.counts.values()) == 24


def test_block_on_gap_exits_1(tmp_path):
    assert run(make_repo(tmp_path, block_on="fail, gap")).exit_code == 1


def test_evidence_linked_from_markers_and_config(tmp_path):
    r = rows(run(make_repo(tmp_path)))
    ev42 = {e.key: e for e in r["4.2"].evidence}
    assert set(ev42) == {"speed_field_bands:config/safety_fields.yaml", "test:tests.test_braking::test_stop_inside_field"}
    assert ev42["test:tests.test_braking::test_stop_inside_field"].linked_by == "marker"
    keys48 = [e.key for e in r["4.8"].evidence]
    assert keys48 == sorted(keys48)                     # evidence sorted by key
    assert "test:tests.test_fields::test_front_field_width" in keys48


def test_demo_pr1_both_raised_to_1_3(tmp_path):
    base = run(make_repo(tmp_path / "main")).to_dict()
    report = run(make_repo(tmp_path / "pr", max_vel_x=1.3, doc_max=1.3), baseline=base)
    r = rows(report)
    assert r["4.2"].status == "FAIL" and r["4.8"].status == "FAIL"
    assert r["4.3"].status == "PASS"                      # 1.3 ≤ documented 1.3
    assert report.exit_code == 1
    assert report.regressed_count == 2
    changes = {c.clause_id: c for c in report.changes}
    assert set(changes) == {"4.2", "4.8"}
    c = changes["4.2"]
    assert (c.before, c.after, c.regression) == ("NEEDS_HARDWARE", "FAIL", True)
    ev = {e.name: e for e in c.evidence_changes}
    assert (ev["speed_field_bands"].before, ev["speed_field_bands"].after) == ("pass", "fail")
    assert ev["speed_field_bands"].message == "no protective field covers 1.2–1.3 m/s"
    braking = ev["tests.test_braking::test_stop_inside_field"]
    assert (braking.before, braking.after) == ("pass", "fail")
    assert "1.467 m exceeds field 1.35 m" in braking.message


def test_demo_pr2_config_drift_isolated_to_4_3(tmp_path):
    base = run(make_repo(tmp_path / "main")).to_dict()
    report = run(make_repo(tmp_path / "pr", max_vel_x=1.22), baseline=base)
    r = rows(report)
    assert r["4.3"].status == "FAIL"
    assert r["4.3"].evidence[0].message == "configured 1.22 m/s > documented max 1.2 m/s — source: Technical file TF-02 §3.1"
    assert r["4.2"].status == "NEEDS_HARDWARE" and r["4.8"].status == "NEEDS_HARDWARE"
    assert [(c.clause_id, c.before, c.after) for c in report.changes] == [("4.3", "PASS", "FAIL")]
    assert report.regressed_count == 1 and report.exit_code == 1


def test_rerun_same_commit_has_no_changes_and_identical_json(tmp_path):
    root = make_repo(tmp_path)
    first = run(root).to_dict()
    # Durations differ between runs; they must not show up as changes.
    xml = root / "build/test_results/pytest.xml"
    xml.write_text(xml.read_text().replace('time="0.01"', 'time="0.37"'))
    second = run(root, baseline=first)
    assert second.changes == [] and second.regressed_count == 0
    third = run(root)
    second_d, third_d = second.to_dict(), third.to_dict()
    second_d["baseline"] = third_d["baseline"]
    assert json.dumps(second_d, sort_keys=False) == json.dumps(third_d, sort_keys=False)


def test_report_json_has_per_evidence_details(tmp_path):
    d = run(make_repo(tmp_path)).to_dict()
    json.dumps(d)  # serialisable
    assert d["schema_version"] == 1 and d["disclaimer"] == "Pre-assessment evidence — not a certification."
    assert [c["id"] for c in d["clauses"]][:3] == ["4.1", "4.2", "4.3"]
    sfb = next(e for e in next(c for c in d["clauses"] if c["id"] == "4.2")["evidence"] if e["kind"] == "speed_field_bands")
    assert sfb["outcome"] == "pass" and sfb["trust"] == "analytic"
    assert [b["band"] for b in sfb["details"]["bands"]] == [1, 2, 3]
    assert set(sfb["details"]["bands"][0]) == {"band", "v_min", "v_max", "stop_field_m", "required_m", "margin_m", "ok",
                                                "max_supported_speed_mps"}
    assert d["run"] == {"generated_at": "2026-12-20T12:00:00+00:00", "commit": "abc123", "branch": "feature/speed"}


# ---------------------------------------------------------------- exit code 2 conditions


def test_missing_results_with_test_evidence_raises(tmp_path):
    root = make_repo(tmp_path, write_results=False)
    with pytest.raises(ResultsError, match='results glob "build/test_results/\\*\\*/\\*.xml"'):
        run(root)


def test_missing_results_ok_without_test_evidence(tmp_path):
    root = make_repo(tmp_path, write_results=False)
    text = (root / "foretell.yaml").read_text().replace(
        '      - test: "test_fields::*"\n        trust: config\n', "")
    assert "test_fields" not in text
    (root / "foretell.yaml").write_text(text)
    report = run(root)
    assert report.warnings == ['no test results found for results glob "build/test_results/**/*.xml"']
    assert rows(report)["4.3"].status == "PASS"


def test_truncated_results_file_raises(tmp_path):
    root = make_repo(tmp_path)
    xml = root / "build/test_results/pytest.xml"
    xml.write_text(xml.read_text()[:120])
    with pytest.raises(ResultsError, match="build/test_results/pytest.xml"):
        run(root)


# ---------------------------------------------------------------- markers, sub-clauses, roll-up


def test_marker_edge_cases(tmp_path):
    cases = team_cases(1.0) + [
        ("tests.test_tow", "test_hitch", "passed", ["4.10"], ""),
        ("tests.test_x", "test_unknown", "passed", ["9.9"], ""),
        ("tests.test_x", "test_badtrust", "passed", ["4.5;trust=witnessed"], ""),
        ("tests.test_rear", "test_rear_field", "failed", ["4.8.2"], "rear field too short"),
    ]
    report = run(make_repo(tmp_path, cases=cases))
    r = rows(report)
    assert r["4.10"].status == "N/A" and r["4.10"].evidence == []
    assert r["4.10"].notes == ["1 test linked by marker ignored (applies: false)"]
    assert any("'9.9': no such clause" in w for w in report.warnings)
    assert any("unknown trust 'witnessed'" in w for w in report.warnings)
    assert r["4.5"].status == "GAP"
    # marker-only sub-clause row, rolled up into 4.8
    assert r["4.8.2"].status == "FAIL" and r["4.8.2"].is_subclause
    assert r["4.8"].own_status == "NEEDS_HARDWARE" and r["4.8"].status == "FAIL"
    ids = [c.id for c in report.clauses]
    assert ids.index("4.8.2") == ids.index("4.8") + 1
    assert report.exit_code == 1


def test_config_trust_wins_over_marker(tmp_path):
    root = make_repo(tmp_path)
    text = (root / "foretell.yaml").read_text().replace(
        '  "4.2":\n    evidence:\n',
        '  "4.2":\n    evidence:\n      - test: "test_braking::*"\n        trust: hardware_witnessed\n')
    assert "hardware_witnessed" in text
    (root / "foretell.yaml").write_text(text)
    r = rows(run(root))
    braking = next(e for e in r["4.2"].evidence if e.kind == "test")
    assert braking.trust == "hardware_witnessed" and braking.linked_by == "foretell.yaml"
    assert r["4.2"].status == "PASS"


def test_subclause_exception_and_parent_left_out_of_rollup(tmp_path):
    root = make_repo(tmp_path)
    text = (root / "foretell.yaml").read_text() + (
        '  "6.2": {applies: true, exception: "Handled by integrator"}\n'
        '  "4.4.1": {applies: true, exception: "Charging station supplied by customer"}\n')
    (root / "foretell.yaml").write_text(text)
    report = run(root)
    r = rows(report)
    assert r["6.2"].status == "EXCEPTION"
    assert r["6"].status == "DOC"                 # parent has its own entry: DOC beats EXCEPTION
    assert r["4.4"].own_status is None             # no own entry, no markers: left out of roll-up
    assert r["4.4"].status == "EXCEPTION"
    assert report.declared_exceptions == ["4.4.1", "6.2", "A"]


def test_subclause_failure_counts_once_in_regressions(tmp_path):
    base = run(make_repo(tmp_path / "main")).to_dict()
    cases = team_cases(1.0) + [("tests.test_rear", "test_rear_field", "failed", ["4.8.2"], "short")]
    report = run(make_repo(tmp_path / "pr", cases=cases), baseline=base)
    assert {c.clause_id for c in report.changes} == {"4.8", "4.8.2"}
    assert report.regressed_count == 1


def test_duplicate_test_in_two_files_worse_outcome_wins(tmp_path):
    root = make_repo(tmp_path)
    (root / "build/test_results/rerun.xml").write_text(junit([
        ("tests.test_fields", "test_front_field_width", "failed", [], "flaky failure")]))
    r = rows(run(root))
    ev = next(e for e in r["4.8"].evidence if e.key == "test:tests.test_fields::test_front_field_width")
    assert ev.outcome == "fail" and ev.trust == "config"
    assert ev.notes == ["flaky: outcomes differed across runs"]
    assert r["4.8"].status == "FAIL"


def test_flaky_failed_then_passed_keeps_fail(tmp_path):
    cases = [c if c[1] != "test_front_field_width" else (c[0], c[1], "failed", [], "timeout") for c in team_cases(1.0)]
    root = make_repo(tmp_path, cases=cases)
    (root / "build/test_results/rerun.xml").write_text(junit([
        ("tests.test_fields", "test_front_field_width", "passed", [], "")]))
    ev = next(e for e in rows(run(root))["4.8"].evidence if e.name.endswith("test_front_field_width"))
    assert ev.outcome == "fail" and ev.notes == ["flaky: outcomes differed across runs"]


def test_same_outcome_twice_is_not_flaky(tmp_path):
    root = make_repo(tmp_path)
    (root / "build/test_results/copy.xml").write_text((root / "build/test_results/pytest.xml").read_text())
    ev = next(e for e in rows(run(root))["4.8"].evidence if e.name.endswith("test_front_field_width"))
    assert ev.notes == []


def test_missing_document_file_is_gap(tmp_path):
    root = make_repo(tmp_path)
    (root / "docs/technical_file.md").unlink()
    r = rows(run(root))["6"]
    assert r.status == "GAP" and r.notes == ["listed document not found: docs/technical_file.md"]
    assert r.evidence_count == 0


def test_fail_to_na_listed_for_review_end_to_end(tmp_path):
    base = run(make_repo(tmp_path / "main", max_vel_x=1.22)).to_dict()     # 4.3 FAIL on main
    root = make_repo(tmp_path / "pr", max_vel_x=1.22)
    text = (root / "foretell.yaml").read_text()
    start, end = text.index('  "4.3":'), text.index('  "4.8":')
    (root / "foretell.yaml").write_text(text[:start] + '  "4.3": {applies: false, reason: "Speed limited in drive firmware"}\n' + text[end:])
    report = run(root, baseline=base)
    assert report.regressed_count == 0 and report.exit_code == 0
    assert [(i.clause_id, i.before, i.after, i.why) for i in report.needs_review] == [("4.3", "FAIL", "N/A", "moved to N/A")]
    assert report.to_dict()["needs_review"][0]["after_reason"] == "Speed limited in drive firmware"


def test_exception_clause_with_failing_marker_test_fails(tmp_path):
    cases = team_cases(1.0) + [("tests.test_zones", "test_zone_map", "failed", ["A"], "zone overlap")]
    r = rows(run(make_repo(tmp_path, cases=cases)))
    assert r["A"].status == "FAIL"
    assert r["A"].notes[0] == "clause declared as exception; linked test failed"
