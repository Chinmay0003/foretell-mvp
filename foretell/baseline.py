"""Baseline storage: a local file, or a dedicated git branch (default `foretell-baseline`).

The branch holds only baseline.json (and index.html when the report is published), so it never
touches main and works when main is protected. Publishing uses git plumbing (hash-object, mktree,
commit-tree, push): no checkout or worktree, and the job's working tree is left alone.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from .engine import load_baseline, results_signature

BASELINE_FILE = "baseline.json"
REPORT_FILE = "index.html"
BOT_NAME = "github-actions[bot]"
BOT_EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"


class BaselineError(Exception):
    pass


# ---------------------------------------------------------------- record and compare


def make_baseline(report: dict) -> dict:
    """The report plus a record of where its results came from (commit, branch, date)."""
    run = report.get("run") or {}
    out = dict(report)
    out["baseline_record"] = {"commit": run.get("commit"), "branch": run.get("branch"),
                              "date": run.get("generated_at")}
    return out


def unchanged(old: dict | None, new: dict) -> bool:
    """True when only run details (timestamp, commit, durations) differ."""
    return old is not None and results_signature(old) == results_signature(new)


def dumps(d: dict) -> str:
    return json.dumps(d, indent=2, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------- git helpers


def _git(repo: Path, *args: str, input: bytes | None = None, check: bool = True) -> subprocess.CompletedProcess:
    env = dict(os.environ)
    env.setdefault("GIT_AUTHOR_NAME", BOT_NAME)
    env.setdefault("GIT_AUTHOR_EMAIL", BOT_EMAIL)
    env.setdefault("GIT_COMMITTER_NAME", BOT_NAME)
    env.setdefault("GIT_COMMITTER_EMAIL", BOT_EMAIL)
    env["GIT_TERMINAL_PROMPT"] = "0"
    p = subprocess.run(["git", *args], cwd=repo, input=input, capture_output=True, env=env, timeout=120)
    if check and p.returncode != 0:
        raise BaselineError(f"git {' '.join(args)} failed: {p.stderr.decode(errors='replace').strip()}")
    return p


def _remote_ref(remote: str, branch: str) -> str:
    return f"refs/remotes/{remote}/{branch}"


def _fetch(repo: Path, remote: str, branch: str) -> bool:
    """Fetch the baseline branch. False when the remote has no such branch yet."""
    p = _git(repo, "fetch", "--no-tags", "--depth=1", remote,
             f"+refs/heads/{branch}:{_remote_ref(remote, branch)}", check=False)
    if p.returncode == 0:
        return True
    err = p.stderr.decode(errors="replace")
    if "couldn't find remote ref" in err or "not our ref" in err:
        return False
    raise BaselineError(f"could not fetch branch {branch} from {remote}: {err.strip()}")


def _show(repo: Path, ref: str, path: str) -> bytes | None:
    p = _git(repo, "show", f"{ref}:{path}", check=False)
    return p.stdout if p.returncode == 0 else None


# ---------------------------------------------------------------- fetch and publish


def fetch_baseline(repo: str | Path, branch: str, dest: str | Path, remote: str = "origin") -> bool:
    """Copy baseline.json from the baseline branch to dest. False (and no file) on the first run."""
    repo, dest = Path(repo), Path(dest)
    if not _fetch(repo, remote, branch):
        return False
    data = _show(repo, _remote_ref(remote, branch), BASELINE_FILE)
    if data is None:
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_bytes(data)
    return True


def publish_baseline(repo: str | Path, branch: str, report_path: str | Path, *, remote: str = "origin",
                     report_html: str | Path | None = None, force: bool = False) -> tuple[bool, str]:
    """Commit the report as baseline.json (plus index.html if given) to the baseline branch and push.

    Returns (changed, message). Writes nothing when results are unchanged, unless force is set.
    """
    repo = Path(repo)
    new, problem = load_baseline(report_path)
    if new is None:
        raise BaselineError(problem or f"no report at {report_path}; run `foretell evaluate` first")

    exists = _fetch(repo, remote, branch)
    parent = _remote_ref(remote, branch) if exists else None
    old = None
    if parent:
        raw = _show(repo, parent, BASELINE_FILE)
        if raw is not None:
            try:
                old = json.loads(raw)
            except ValueError:
                old = None
    if not force and unchanged(old, new):
        sha = ((old or {}).get("baseline_record") or {}).get("commit") or "unknown commit"
        return False, f"Baseline unchanged: results match {branch} (from main at {sha[:7]}). Nothing pushed."

    baseline = make_baseline(new)
    entries = [(BASELINE_FILE, dumps(baseline).encode("utf-8"))]
    if report_html is not None:
        entries.append((REPORT_FILE, Path(report_html).read_bytes()))
    tree_lines = []
    for name, content in sorted(entries):
        blob = _git(repo, "hash-object", "-w", "--stdin", input=content).stdout.decode().strip()
        tree_lines.append(f"100644 blob {blob}\t{name}")
    tree = _git(repo, "mktree", input=("\n".join(tree_lines) + "\n").encode()).stdout.decode().strip()

    sha = (baseline["baseline_record"].get("commit") or "unknown commit")[:7]
    message = f"Foretell baseline: results from main at {sha}"
    args = ["commit-tree", tree, "-m", message]
    if parent:
        args[2:2] = ["-p", parent]
    commit = _git(repo, *args).stdout.decode().strip()
    _git(repo, "push", remote, f"{commit}:refs/heads/{branch}")
    return True, f"Baseline updated: {branch} now holds results from {sha}."
