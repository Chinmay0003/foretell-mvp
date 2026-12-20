"""Baseline branch storage, against real temporary git repos with a local bare repo as the remote."""

import json
import subprocess

import pytest

from foretell.baseline import fetch_baseline, publish_baseline


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, check=True).stdout.strip()


@pytest.fixture
def repos(tmp_path):
    remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
    work = tmp_path / "work"
    subprocess.run(["git", "clone", "-q", str(remote), str(work)], check=True, capture_output=True)
    git(work, "config", "user.name", "t")
    git(work, "config", "user.email", "t@example.invalid")
    (work / "README.md").write_text("amr\n")
    git(work, "add", "-A")
    git(work, "commit", "-qm", "init")
    git(work, "push", "-q", "origin", "main")
    return remote, work


def write_report(path, commit, status="PASS", generated="2026-12-20T12:00:00+00:00"):
    d = {"schema_version": 1, "run": {"commit": commit, "branch": "main", "generated_at": generated},
         "clauses": [{"id": "4.3", "status": status, "reason": None, "exception": None,
                      "evidence": [{"key": "max_param:x", "outcome": "pass" if status == "PASS" else "fail"}]}]}
    path.write_text(json.dumps(d))
    return path


def test_fetch_missing_branch_means_no_baseline(repos, tmp_path):
    _, work = repos
    dest = tmp_path / "b.json"
    assert fetch_baseline(work, "foretell-baseline", dest) is False and not dest.exists()


def test_publish_creates_orphan_branch_with_only_baseline(repos, tmp_path):
    remote, work = repos
    report = write_report(tmp_path / "r.json", "aaaaaaa1111")
    changed, msg = publish_baseline(work, "foretell-baseline", report)
    assert changed and msg == "Baseline updated: foretell-baseline now holds results from aaaaaaa."
    assert git(remote, "ls-tree", "--name-only", "foretell-baseline") == "baseline.json"
    assert git(remote, "log", "--format=%s", "foretell-baseline") == "Foretell baseline: results from main at aaaaaaa"
    assert git(remote, "log", "--format=%an", "foretell-baseline") == "github-actions[bot]"
    # Orphan: no shared history with main, and main is untouched.
    assert git(remote, "rev-list", "--count", "foretell-baseline") == "1"
    assert git(remote, "ls-tree", "--name-only", "main") == "README.md"
    dest = tmp_path / "fetched.json"
    assert fetch_baseline(work, "foretell-baseline", dest)
    assert json.loads(dest.read_text())["baseline_record"]["commit"] == "aaaaaaa1111"


def test_unchanged_results_push_nothing(repos, tmp_path):
    remote, work = repos
    publish_baseline(work, "foretell-baseline", write_report(tmp_path / "r.json", "aaaaaaa1111"))
    head = git(remote, "rev-parse", "foretell-baseline")
    changed, msg = publish_baseline(work, "foretell-baseline",
                                    write_report(tmp_path / "r2.json", "bbbbbbb2222", generated="2026-12-21T09:00:00+00:00"))
    assert not changed and msg.startswith("Baseline unchanged") and "aaaaaaa" in msg
    assert git(remote, "rev-parse", "foretell-baseline") == head


def test_changed_results_add_one_commit(repos, tmp_path):
    remote, work = repos
    publish_baseline(work, "foretell-baseline", write_report(tmp_path / "r.json", "aaaaaaa1111"))
    changed, _ = publish_baseline(work, "foretell-baseline", write_report(tmp_path / "r2.json", "ccccccc3333", "FAIL"))
    assert changed
    assert git(remote, "rev-list", "--count", "foretell-baseline") == "2"
    assert git(remote, "log", "-1", "--format=%s", "foretell-baseline") == "Foretell baseline: results from main at ccccccc"


def test_force_and_report_html(repos, tmp_path):
    remote, work = repos
    report = write_report(tmp_path / "r.json", "aaaaaaa1111")
    publish_baseline(work, "foretell-baseline", report)
    html = tmp_path / "report.html"
    html.write_text("<!DOCTYPE html><title>r</title>")
    changed, _ = publish_baseline(work, "foretell-baseline", report, report_html=html, force=True)
    assert changed
    assert git(remote, "ls-tree", "--name-only", "foretell-baseline").split() == ["baseline.json", "index.html"]
    assert git(remote, "show", "foretell-baseline:index.html") == "<!DOCTYPE html><title>r</title>"


def test_working_tree_untouched(repos, tmp_path):
    _, work = repos
    (work / "local.txt").write_text("uncommitted")
    publish_baseline(work, "foretell-baseline", write_report(tmp_path / "r.json", "aaaaaaa1111"))
    assert git(work, "rev-parse", "--abbrev-ref", "HEAD") == "main"
    assert (work / "local.txt").read_text() == "uncommitted"
    assert "local.txt" in git(work, "status", "--porcelain")
