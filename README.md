# Foretell

Foretell maps an AMR team's **existing test results** (JUnit XML from pytest, gtest, launch_testing or colcon) and a few built-in config checks to ISO 3691-4:2023 clauses. On every pull request it posts one sticky comment, uploads a clause-by-clause evidence report (HTML, CSV for Excel, JSON) and fails the check when a clause status is in `block_on`.

**Pre-assessment evidence — not a certification.** Clause numbers and short paraphrased topics only; no text from the standard is included.

The full specification is in [docs/SPEC.md](docs/SPEC.md).

## Quick start (local)

```sh
pip install /path/to/foretell          # or: pip install "git+https://github.com/<you>/foretell@v0.1.0"
foretell init                          # writes foretell.yaml; fill in robot, results, one clause
python -m pytest --junitxml=build/test_results/pytest.xml
foretell evaluate                      # writes foretell-report/
```

Link pytest tests to clauses in code with `@pytest.mark.clause("4.8")`. Tests from other runners are linked by glob in `foretell.yaml`.

## GitHub Actions

Copy one PR workflow and one main workflow from [examples/workflows/](examples/workflows/) into `.github/workflows/`, and replace `your-org/foretell@v0.1.0` with where this action lives.

| File | Runs on | What it does |
|---|---|---|
| `foretell-pr.yml` | self-hosted | PR gate, guarded against fork PRs |
| `foretell-pr-ubuntu.yml` | ubuntu-latest | PR gate (used by the demo) |
| `foretell-main.yml` | self-hosted | evaluates main, updates the `foretell-baseline` branch |
| `foretell-main-ubuntu.yml` | ubuntu-latest | the same, GitHub-hosted |

On a pull request the action:
1. installs Foretell from the action's own checkout, which is pinned by the tag in `uses:`;
2. runs `results-command` if given, ignoring its exit code, because failing tests are evidence;
3. fetches the baseline from the `foretell-baseline` branch;
4. evaluates;
5. uploads the report;
6. writes `comment.md` with the report link;
7. posts or updates the sticky comment and writes the job summary;
8. finally fails the job with Foretell's exit code.

The report is uploaded even when the check fails.

### Action inputs

| Input | Default | |
|---|---|---|
| `mode` | `pr` | `pr` gates a PR. `main` evaluates main and updates the baseline branch. |
| `config` | `foretell.yaml` | |
| `results-command` | | Test command writing JUnit XML. Runs after Foretell is installed, so the pytest marker plugin is active. |
| `out` | `foretell-report` | |
| `csv-delimiter` | | `,` or `;`; empty uses `csv_delimiter` from foretell.yaml |
| `python-version` | | Runs `actions/setup-python` first; empty uses the runner's `python3` |
| `baseline-branch` | `foretell-baseline` | |
| `publish-report` | `false` | `main` only. See [Stable report link](#stable-report-link-optional). |
| `artifact-name` | `foretell-report` | |
| `github-token` | `github.token` | |
| `comment-author` | `github-actions[bot]` | Change it if you post with a GitHub App or another token |
| `pip-args` | | e.g. `--index-url https://pypi.internal/simple` on offline runners |

Foretell is installed into the runner's current Python with pip. On a self-hosted runner whose system Python refuses pip installs ("externally managed environment"), set `python-version` or activate a virtualenv first.

### Making the check required (so it actually blocks merges)

Foretell fails its check. Whether a failed check **blocks the merge** is up to your branch protection. Foretell can't know, so its comment says "Foretell check failed", never "merge blocked".

1. Let the PR workflow run once, so GitHub knows the check name `Foretell`.
2. Go to **Settings → Rules → Rulesets → New branch ruleset**, or the classic **Settings → Branches → Add rule**.
3. Target `main`.
4. Turn on **Require a pull request before merging** and **Require status checks to pass**, then add the check **`Foretell`**.
5. Don't apply rules that block pushes to `foretell-baseline`, or the main workflow can't update the baseline.

Branch rulesets and protection on **private** repositories need GitHub Pro, Team or Enterprise. On GitHub Free they only apply to public repositories.

### Exit codes in CI

| Code | Meaning | The job |
|---|---|---|
| 0 | No clause status is in `block_on` | passes |
| 1 | A clause status is in `block_on`, e.g. a clause FAILs and `block_on: [fail]` | fails; the comment lists regressed and failing clauses |
| 2 | Foretell could not evaluate: invalid `foretell.yaml`, no JUnit XML for a results glob, an unreadable results file, or an unexpected error | fails; the comment says why and what to check, and no stale results are left |

On `main` the baseline is recorded first. A blocking status on main then fails the job, with a note that it was merged without the check being required.

### Baseline

The baseline is stored on a dedicated **`foretell-baseline`** branch, holding only `baseline.json`. Nothing is ever committed to `main`, so this works with a protected main.

- The main workflow updates the branch only when results change. Timestamps, commit ids and test durations alone don't count.
- PR runs compare against it: "vs baseline from main abc1234".
- The main workflow needs `permissions: contents: write`.

For local runs, `foretell baseline update` writes `.foretell/baseline.json` instead.

### Fork pull requests

- **Never use self-hosted runners for fork PRs on public repositories.** A fork PR runs its author's code on your machine. `foretell-pr.yml` only runs for PRs whose branch is in the same repository: `if: github.event.pull_request.head.repo.full_name == github.repository`.
- For a fork PR, that job is skipped, and GitHub treats a skipped required check as passing. If you accept fork PRs, gate them with the `ubuntu-latest` workflow, or require a review.
- On GitHub-hosted runners, fork PRs get a read-only token, so the comment can't be posted. The result is still in the job summary on the run page, and the job does not fail because of that.
- Don't switch to `pull_request_target` to get comments on fork PRs: it runs untrusted code with a write token.

### Stable report link (optional)

With `publish-report: true` in the main workflow, the latest report from main is also committed as `index.html` on `foretell-baseline`. Point **Settings → Pages → Deploy from a branch → `foretell-baseline` / root** at it, and a safety lead gets one URL to click.

**A Pages site is public on most GitHub plans, even when the repository is private.** Turning this on publishes the report outside the runner. It's off by default.

## What leaves the runner

Your code and test data never leave the runner. Foretell makes no calls to any service of its own or anywhere else. It only talks to **your GitHub**, through the workflow's token, and stores there:

- the **PR comment** (summary text);
- the **job summary**: the same text, shown on the run page and stored with the workflow run;
- the **report artifact** (`report.html`, `.csv`, `.json`, `comment.md`), kept for your repository's artifact retention period;
- the **`foretell-baseline` branch**, holding `baseline.json`: statuses, test names, failure messages and config values;
- **GitHub Pages**, only if you turn on `publish-report`. This is public on most plans.

Installing the action downloads Foretell's two dependencies, `pyyaml` and `jinja2`, from your package index. Use `pip-args` to point at an internal mirror.

## Development

```sh
uv venv --python 3.11 .venv
uv pip install --python .venv -e ".[test]"
.venv/bin/python -m pytest
```

Runtime dependencies are kept broad (`pyyaml>=5.4`, `jinja2>=3.0`), so installing into a team's test environment doesn't conflict with their pinned versions.
