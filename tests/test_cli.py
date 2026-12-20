import json
import os
import subprocess
import sys

import pytest

from foretell.cli import main

from amr_repo import make_repo


@pytest.fixture(autouse=True)
def no_github_env(monkeypatch):
    for k in ("GITHUB_EVENT_PATH", "GITHUB_SHA", "GITHUB_HEAD_REF", "GITHUB_REF_NAME", "GITHUB_SERVER_URL",
              "GITHUB_REPOSITORY", "GITHUB_RUN_ID"):
        monkeypatch.delenv(k, raising=False)


def run_cli(capsys, *argv):
    code = main(list(argv))
    out, err = capsys.readouterr()
    return code, out, err


def evaluate_in(capsys, root, *extra):
    return run_cli(capsys, "evaluate", "--config", str(root / "foretell.yaml"), "--out", str(root / "foretell-report"), *extra)


# ---------------------------------------------------------------- init


def test_init_writes_valid_config_then_evaluate_runs(capsys, tmp_path):
    cfg = tmp_path / "foretell.yaml"
    code, out, _ = run_cli(capsys, "init", "--config", str(cfg))
    assert code == 0 and cfg.is_file()
    assert "Fill in these three things first:" in out
    assert "1. robot:" in out and "2. results:" in out and "4.3 Speed control with max_param" in out
    text = cfg.read_text(encoding="utf-8")
    for cid in ('"4.1"', '"5.1"', '"A"', '"E"'):
        assert f"  # {cid}" in text
    # No tests linked, no results: evaluate still works and everything is GAP.
    code, out, err = evaluate_in(capsys, tmp_path)
    assert code == 0, err
    assert out.rstrip().endswith(
        "foretell: ⚠️ No evidence yet for 24 clauses — add evidence in foretell.yaml — exit 0: no clause is FAIL (block_on is [fail])")
    report = json.loads((tmp_path / "foretell-report/report.json").read_text())
    assert report["summary"]["GAP"] == 24
    assert report["warnings"] == ['no test results found for results glob "build/test_results/**/*.xml"']


def test_init_model_and_type(capsys, tmp_path):
    cfg = tmp_path / "foretell.yaml"
    run_cli(capsys, "init", "--config", str(cfg), "--model", 'Tug "X" 3', "--type", "tugger")
    text = cfg.read_text(encoding="utf-8")
    assert 'model: "Tug \\"X\\" 3"' in text and "type: tugger" in text


def test_init_refuses_to_overwrite(capsys, tmp_path):
    cfg = tmp_path / "foretell.yaml"
    cfg.write_text("keep me")
    code, _, err = run_cli(capsys, "init", "--config", str(cfg))
    assert code == 2 and "already exists" in err and cfg.read_text() == "keep me"
    assert run_cli(capsys, "init", "--config", str(cfg), "--force")[0] == 0


# ---------------------------------------------------------------- evaluate


def test_evaluate_baseline_then_pr1(capsys, tmp_path):
    main_repo = make_repo(tmp_path / "main")
    code, out, _ = evaluate_in(capsys, main_repo)
    assert code == 0
    assert out.rstrip().endswith("exit 0: no clause is FAIL (block_on is [fail])")
    assert "no baseline from main yet" in out

    # Record the baseline into the PR repo, then evaluate demo PR 1.
    pr = make_repo(tmp_path / "pr", max_vel_x=1.3, doc_max=1.3)
    code, out, _ = run_cli(capsys, "baseline", "update", "--report", str(main_repo / "foretell-report/report.json"),
                           "--baseline", str(pr / ".foretell/baseline.json"))
    assert code == 0 and "Baseline updated" in out
    code, out, _ = evaluate_in(capsys, pr)
    assert code == 1
    assert "Pre-assessment evidence — not a certification." in out
    assert "  4.2 Braking system · 4.8 Protective devices: NEEDS_HARDWARE → FAIL" in out
    assert "    Fix: add a field set for 1.2–1.3 m/s with stop field ≥ 1.52 m, or keep max speed ≤ 1.2 m/s" in out
    assert out.rstrip().endswith(
        "foretell: ❌ 2 clauses regressed · Foretell check failed — exit 1: 4.2, 4.8 are FAIL, and block_on is [fail]")
    assert "vs baseline from main" in out
    for name in ("report.html", "report.csv", "report.json", "comment.md"):
        assert (pr / "foretell-report" / name).is_file()
    assert "vs baseline from main" in (pr / "foretell-report/comment.md").read_text()  # no git here, so no sha


def test_evaluate_quiet_prints_verdict_only(capsys, tmp_path):
    root = make_repo(tmp_path, max_vel_x=1.22)
    code, out, _ = evaluate_in(capsys, root, "--quiet")
    assert code == 1
    assert out == "foretell: ❌ 1 clause failing · Foretell check failed — exit 1: 4.3 is FAIL, and block_on is [fail]\n"


def test_evaluate_csv_delimiter_flag_overrides_config(capsys, tmp_path):
    root = make_repo(tmp_path)
    (root / "foretell.yaml").write_text((root / "foretell.yaml").read_text() + 'csv_delimiter: ";"\n')
    evaluate_in(capsys, root)
    assert (root / "foretell-report/report.csv").read_text(encoding="utf-8-sig").startswith("clause;parent;")
    evaluate_in(capsys, root, "--csv-delimiter", ",")
    assert (root / "foretell-report/report.csv").read_text(encoding="utf-8-sig").startswith("clause,parent,")


def test_evaluate_github_links(capsys, tmp_path, monkeypatch):
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/amr")
    monkeypatch.setenv("GITHUB_RUN_ID", "42")
    monkeypatch.setenv("GITHUB_SHA", "deadbeefcafe")
    root = make_repo(tmp_path)
    evaluate_in(capsys, root)
    html = (root / "foretell-report/report.html").read_text()
    assert 'href="https://github.com/acme/amr/blob/deadbeefcafe/config/nav2_params.yaml"' in html
    comment = (root / "foretell-report/comment.md").read_text()
    assert "[Full evidence report](https://github.com/acme/amr/actions/runs/42)" in comment


# ---------------------------------------------------------------- exit code 2: error comment, no stale results


def test_missing_results_exit_2_with_error_comment_and_no_stale_report(capsys, tmp_path):
    root = make_repo(tmp_path)
    assert evaluate_in(capsys, root)[0] == 0          # a good run leaves a full report...
    for f in (root / "build/test_results").iterdir():
        f.unlink()
    code, out, err = evaluate_in(capsys, root)        # ...then the test step writes nothing
    assert code == 2
    assert 'no test results found for results glob "build/test_results/**/*.xml"' in err
    assert "Check: did the test step run and write JUnit XML?" in err
    assert "could not evaluate — exit 2" in out
    rep = root / "foretell-report"
    assert sorted(p.name for p in rep.iterdir()) == ["comment.md"]   # previous results removed
    comment = (rep / "comment.md").read_text()
    assert comment == (
        "<!-- foretell -->\n"
        '### ⚠️ Foretell could not evaluate — no test results found for results glob "build/test_results/**/*.xml"\n'
        "\n"
        "Check: did the test step run and write JUnit XML?\n"
        "\n"
        "_Pre-assessment evidence — not a certification._\n")


def test_truncated_results_exit_2_names_file(capsys, tmp_path):
    root = make_repo(tmp_path)
    xml = root / "build/test_results/pytest.xml"
    xml.write_text(xml.read_text()[:100])
    code, _, err = evaluate_in(capsys, root)
    assert code == 2
    comment = (root / "foretell-report/comment.md").read_text()
    assert "cannot read test results file build/test_results/pytest.xml: malformed or truncated XML" in comment
    assert "Check: is the file complete?" in comment


def test_invalid_config_exit_2_names_field(capsys, tmp_path):
    root = make_repo(tmp_path)
    text = (root / "foretell.yaml").read_text().replace("block_on: [fail]", "block_on: [fail, needs_hardware]")
    (root / "foretell.yaml").write_text(text)
    code, _, err = evaluate_in(capsys, root)
    assert code == 2
    comment = (root / "foretell-report/comment.md").read_text()
    assert "### ⚠️ Foretell could not evaluate — " in comment and "foretell.yaml has 1 problem" in comment
    assert '- block_on[1]: expected one of fail, gap, got "needs_hardware"' in comment
    assert "Check: fix foretell.yaml and run `foretell evaluate` locally to check it." in comment
    assert "block_on[1]" in err


def test_unexpected_error_exits_2_not_1(capsys, tmp_path, monkeypatch):
    root = make_repo(tmp_path)

    def boom(*a, **k):
        raise RuntimeError("disk on fire")
    monkeypatch.setattr("foretell.cli.evaluate", boom)
    code, _, err = evaluate_in(capsys, root)
    assert code == 2 and "internal error: RuntimeError: disk on fire" in err
    assert "internal error" in (root / "foretell-report/comment.md").read_text()


# ---------------------------------------------------------------- baseline update


def test_baseline_update_skips_when_only_run_details_changed(capsys, tmp_path):
    root = make_repo(tmp_path)
    evaluate_in(capsys, root)
    rep, base = str(root / "foretell-report/report.json"), str(root / ".foretell/baseline.json")
    assert "Baseline updated" in run_cli(capsys, "baseline", "update", "--report", rep, "--baseline", base)[1]
    first = (root / ".foretell/baseline.json").read_text()
    assert json.loads(first)["baseline_record"]["commit"] == json.loads(first)["run"]["commit"]

    # Same results, different timestamp and durations: nothing written.
    xml = root / "build/test_results/pytest.xml"
    xml.write_text(xml.read_text().replace('time="0.01"', 'time="0.5"'))
    evaluate_in(capsys, root)
    code, out, _ = run_cli(capsys, "baseline", "update", "--report", rep, "--baseline", base)
    assert code == 0 and out.startswith("Baseline unchanged") and "Nothing written." in out
    assert (root / ".foretell/baseline.json").read_text() == first
    assert "Baseline updated" in run_cli(capsys, "baseline", "update", "--report", rep, "--baseline", base, "--force")[1]


def test_baseline_record_drives_wording(capsys, tmp_path):
    root = make_repo(tmp_path)
    evaluate_in(capsys, root)
    rep = json.loads((root / "foretell-report/report.json").read_text())
    rep["run"]["commit"] = "1111111aaaa"
    (root / "foretell-report/report.json").write_text(json.dumps(rep))
    run_cli(capsys, "baseline", "update", "--report", str(root / "foretell-report/report.json"),
            "--baseline", str(root / ".foretell/baseline.json"))
    evaluate_in(capsys, root)
    d = json.loads((root / "foretell-report/report.json").read_text())
    assert d["baseline"]["commit"] == "1111111aaaa" and d["baseline"]["date"]
    assert "vs baseline from main `1111111`" in (root / "foretell-report/comment.md").read_text()
    html = (root / "foretell-report/report.html").read_text()
    assert "results from main at <span class=\"mono\">1111111</span> (last commit where results changed)" in html


def test_baseline_update_without_report(capsys, tmp_path):
    code, _, err = run_cli(capsys, "baseline", "update", "--report", str(tmp_path / "nope.json"),
                           "--baseline", str(tmp_path / "b.json"))
    assert code == 2 and "run `foretell evaluate` first" in err


def test_evaluate_after_baseline_update_has_no_changes(capsys, tmp_path):
    root = make_repo(tmp_path, max_vel_x=1.22)
    evaluate_in(capsys, root)
    run_cli(capsys, "baseline", "update", "--report", str(root / "foretell-report/report.json"),
            "--baseline", str(root / ".foretell/baseline.json"))
    evaluate_in(capsys, root)
    d = json.loads((root / "foretell-report/report.json").read_text())
    assert d["baseline"]["found"] and d["changes"] == [] and d["needs_review"] == []


# ---------------------------------------------------------------- catalogue, help, version


def test_catalogue_table_and_json(capsys):
    code, out, _ = run_cli(capsys, "catalogue")
    assert code == 0 and "ISO 3691-4:2023 (iso3691_4_2023): 24 clauses" in out
    assert "4.10    hardware  Towing trailers" in out
    code, out, _ = run_cli(capsys, "catalogue", "--json")
    assert len(json.loads(out)["clauses"]) == 24


def test_help_lists_exit_codes(capsys):
    for argv in (["--help"], ["evaluate", "--help"]):
        with pytest.raises(SystemExit) as e:
            main(argv)
        assert e.value.code == 0
        out = capsys.readouterr().out
        assert "exit codes:" in out and "  2  Foretell could not evaluate" in out


def test_usage_error_exits_2(capsys):
    with pytest.raises(SystemExit) as e:
        main(["evaluate", "--csv-delimiter", "|"])
    assert e.value.code == 2


def test_installed_console_script_runs(tmp_path):
    exe = os.path.join(os.path.dirname(sys.executable), "foretell")
    r = subprocess.run([exe, "--version"], capture_output=True, text=True)
    assert r.returncode == 0 and r.stdout.strip() == "foretell 0.1.0"
    r = subprocess.run([sys.executable, "-m", "foretell", "catalogue"], capture_output=True, text=True)
    assert r.returncode == 0 and "Towing trailers" in r.stdout


# ---------------------------------------------------------------- CI helpers


def test_ci_comment_adds_artifact_link_and_main_note(capsys, tmp_path):
    root = make_repo(tmp_path, max_vel_x=1.22)
    evaluate_in(capsys, root)
    out = str(root / "foretell-report")
    run_cli(capsys, "ci", "comment", "--out", out, "--report-url", "https://github.com/acme/amr/actions/runs/1/artifacts/9")
    c = (root / "foretell-report/comment.md").read_text()
    assert "[Full evidence report](https://github.com/acme/amr/actions/runs/1/artifacts/9)" in c
    assert "This result is on main" not in c
    run_cli(capsys, "ci", "comment", "--out", out, "--context", "main")
    c = (root / "foretell-report/comment.md").read_text()
    assert "**This result is on main.** A clause in block_on was merged without the Foretell check being required." in c


def test_ci_comment_keeps_error_comment_and_adds_run_link(capsys, tmp_path, monkeypatch):
    root = make_repo(tmp_path, write_results=False)
    assert evaluate_in(capsys, root)[0] == 2
    monkeypatch.setenv("GITHUB_SERVER_URL", "https://github.com")
    monkeypatch.setenv("GITHUB_REPOSITORY", "acme/amr")
    monkeypatch.setenv("GITHUB_RUN_ID", "5")
    run_cli(capsys, "ci", "comment", "--out", str(root / "foretell-report"), "--report-url", "https://x/artifact")
    c = (root / "foretell-report/comment.md").read_text()
    assert c.startswith("<!-- foretell -->\n### ⚠️ Foretell could not evaluate")
    assert "[Workflow run and logs](https://github.com/acme/amr/actions/runs/5)" in c
    assert c.rstrip().endswith("_Pre-assessment evidence — not a certification._")


def test_ci_post_comment_without_github_writes_nothing_and_exits_0(capsys, tmp_path, monkeypatch):
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    c = tmp_path / "comment.md"
    c.write_text("<!-- foretell -->\n### ✅ No failing clauses\n")
    code, out, _ = run_cli(capsys, "ci", "post-comment", "--comment", str(c))
    assert code == 0 and "::warning::Could not post the PR comment (no GITHUB_TOKEN)" in out
    assert "No failing clauses" in summary.read_text()


def test_baseline_fetch_and_publish_commands(capsys, tmp_path):
    remote, work = tmp_path / "remote.git", tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    subprocess.run(["git", "clone", "-q", str(remote), str(work)], check=True, capture_output=True)
    make_repo(work)
    for args in (["config", "user.name", "t"], ["config", "user.email", "t@example.invalid"], ["add", "-A"],
                 ["commit", "-qm", "init"], ["push", "-q", "origin", "main"]):
        subprocess.run(["git", *args], cwd=work, check=True)
    dest = tmp_path / "baseline.json"
    code, out, _ = run_cli(capsys, "baseline", "fetch", "--repo", str(work), "--to", str(dest))
    assert code == 0 and out.startswith("No baseline yet") and not dest.exists()
    evaluate_in(capsys, work)
    code, out, _ = run_cli(capsys, "baseline", "publish", "--repo", str(work),
                           "--report", str(work / "foretell-report/report.json"))
    assert code == 0 and out.startswith("Baseline updated: foretell-baseline")
    code, out, _ = run_cli(capsys, "baseline", "fetch", "--repo", str(work), "--to", str(dest))
    assert code == 0 and dest.is_file()
    code, out, _ = run_cli(capsys, "baseline", "publish", "--repo", str(work),
                           "--report", str(work / "foretell-report/report.json"))
    assert out.startswith("Baseline unchanged")
