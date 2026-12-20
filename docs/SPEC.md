# Foretell v0.1 build spec: clause catalogue + PR gate + evidence report

## How to use this with Claude Code

Save this file in your repo as `docs/SPEC.md`, then start Claude Code with:

> Read docs/SPEC.md fully. We're building Foretell v0.1 exactly as specified: clause catalogue, evaluation engine, evidence report and PR gate. Nothing in "Out of scope".
>
> Work in this order, and stop after each step so I can review:
> 1. Repo scaffold: pyproject, package layout, the clause catalogue YAML (§1), and the `foretell.yaml` schema with validation and clear error messages (§2).
> 2. The evaluation engine (§3): JUnit parsing, pytest clause markers, the `max_param` and `speed_field_bands` config checks, the status rules, the baseline diff and exit codes, with unit tests for every status rule.
> 3. The evidence report (§4): Jinja2 HTML, CSV, JSON and comment.md.
> 4. The CLI (§6).
> 5. The GitHub composite action and example workflows (§5), including the sticky comment and the baseline update on main.
> 6. The demo repo (§7), then run the acceptance criteria (§8) and show me the results.
>
> Before writing code for each step, give me a short plan (files, functions, data structures) and wait for my OK. Keep dependencies minimal. Never include text from the ISO standard, and never use the words "certified" or "compliant" in output. Ask me if anything in the spec is ambiguous rather than guessing.

---

## Revision log

- **r2 (2026-12-20).** The product is aimed at AMR makers. Changes: a `robot:` spec-sheet block (§2.1); declared exceptions and the `EXCEPTION` status (§2.3, §3.3); sub-clause IDs with roll-up (§2.4, §3.4); `max_param` no longer tied to Nav2 (§3.2); a new `speed_field_bands` check (§3.2); a new `analytic` trust level; GAP reasons for unmatched patterns and skipped tests; a marker `trust=` argument; an AMR-style demo with two demo PRs (§7); AMR wording (§4). Decisions from the step 0 review are recorded inline.
- **r3 (2026-12-20).** Open questions resolved: a failing check on an exception clause gives FAIL with a note; regressions are reported with per-evidence changes and the headline "N clauses regressed"; clause 5.1 added to the catalogue; demo PR 2 changed to 1.22 m/s.
- **r4 (2026-12-20).** Annexes B–E added; exit code 2 for missing or unreadable test results; optional `v_min` and overlapping speed bands; the diff ignores run metadata; per-evidence results in report.json; deterministic ordering.
- **r5 (2026-12-20).** "Needs review: applicability changed"; a listed document that is missing gives GAP; flaky-test note; step 3 report requirements (§4); demo gets document evidence for 4.7 and 4.12.
- **r6 (2026-12-20).** Comment groups clauses with identical evidence changes; calculated fixes for `speed_field_bands`; runner prefixes stripped from failure lines in the comment; the headline says "Foretell check failed", not "merge blocked".
- **r7 (2026-12-20).** CLI details: an error comment on exit 2 that replaces any stale results; `baseline update` writes only when results changed and records the commit and date; "vs baseline from main" wording; `--quiet` still prints the verdict; `init` lists what to fill in first; GAP-aware headline.
- **r8 (2026-12-20).** The baseline is stored on a `foretell-baseline` branch, replacing the `[skip ci]` commit to main; GitHub action and example workflows; CI helper commands; fork-PR guard for self-hosted runners.
- **r9 (2026-12-20).** Demo details (§7): `test_modes` carries `trust="config"`, so 4.9 is PASS and NEEDS_HARDWARE is left for 4.2 and 4.8 only; ROS 2-style layout; a placeholder CODEOWNERS; README line on making the check required; demo PR 1 expectation says the Foretell check fails, not that the merge is blocked; the comment's count line leaves out NEEDS_HARDWARE when it is 0 (§4.4).
- **r10 (2026-12-20).** Status rule (§3.3): a `sim`-route clause needs at least one passed `hardware_witnessed` item to PASS; evidence that is only `config`, `sim_only` or `analytic` gives NEEDS_HARDWARE. Other routes are unchanged (4.3 still PASSes on config evidence). Demo: `test_fields` is linked with `trust: config`; 4.9 is now NEEDS_HARDWARE; demo baseline counts NEEDS_HARDWARE 3, PASS 1. Repos live under the Chinmay0003 account: the action is `Chinmay0003/foretell-mvp@v0.1.0`. CODEOWNERS team lines are commented out.

---

## Goal

A developer at an **AMR company** opens a pull request. Foretell collects the results of the team's **existing tests**, plus a few built-in config checks, and maps them to ISO 3691-4 clauses. It then does three things:

1. Posts one PR comment saying which clauses passed, failed or have no evidence, and what changed since `main`.
2. Blocks the merge if a clause fails.
3. Produces a clause-by-clause evidence report (HTML + CSV + JSON) for the safety team.

The simulation engine and change-impact analysis are **out of scope** for v0.1. Tests come from whatever the team already runs (pytest, launch_testing, colcon, gtest), via JUnit XML.

**Scope:** AMRs only for now. `standard` and `robot.type` are extensible so that picking and sorting robots and other standards can come later, but v0.1 builds and tests only the AMR path with ISO 3691-4:2023.

Wording rule everywhere (CLI output, comment, report): **"Pre-assessment evidence — not a certification."** Never say "compliant" or "certified". Use AMR terms: *protective field*, *field set*, *speed band*, *stopping distance*, *payload*, *witness test*.

---

## 1. Clause catalogue (package data)

`foretell/data/iso3691_4_2023.yaml`. Use clause numbers and **short paraphrased topics only**. Do not copy any text from the standard, which is copyrighted.

```yaml
standard: ISO 3691-4:2023
clauses:
  - {id: "4.1",  topic: "General requirements", route: document}
  - {id: "4.2",  topic: "Braking system", route: sim}
  - {id: "4.3",  topic: "Speed control", route: config}
  - {id: "4.4",  topic: "Automatic battery charging", route: hardware}
  - {id: "4.5",  topic: "Load handling", route: hardware}
  - {id: "4.6",  topic: "Steering", route: hardware}
  - {id: "4.7",  topic: "Stability", route: hardware}
  - {id: "4.8",  topic: "Protective devices incl. personnel detection", route: sim}
  - {id: "4.9",  topic: "Operating modes", route: sim}
  - {id: "4.10", topic: "Towing trailers", route: hardware}
  - {id: "4.11", topic: "Safety-related control parts (PL)", route: document}
  - {id: "4.12", topic: "Electromagnetic immunity", route: hardware}
  - {id: "4.13", topic: "Conveyors", route: hardware}
  - {id: "4.14", topic: "Warning systems", route: hardware}
  - {id: "5.1",  topic: "Verification: general", route: document}
  - {id: "5.2",  topic: "Verification: personnel detection tests", route: sim}
  - {id: "5.3",  topic: "Verification: stability tests", route: hardware}
  - {id: "5.4",  topic: "Verification: fitness for purpose", route: hardware}
  - {id: "6",    topic: "Information for use", route: document}
  - {id: "A",    topic: "Annex A: operating zones", route: document}
  - {id: "B",    topic: "Annex B: list of significant hazards", route: document}
  - {id: "C",    topic: "Annex C: rated capacity", route: document}
  - {id: "D",    topic: "Annex D: load transfer operations", route: document}
  - {id: "E",    topic: "Annex E: verification of safety requirements", route: document}
```

`route` is the normal way evidence is produced: `sim`, `config`, `hardware` or `document`.

Coverage was checked against the standard's contents page: clause 4 runs from 4.1 to 4.14, clause 5 from 5.1 to 5.4, and there are annexes A to E. Sub-clauses such as 6.1–6.4 or 4.9.4 are not catalogue entries; they are accepted through the parent lookup (§2.4). A unit test checks that this list and the package YAML are identical.

## 2. Project config in the customer repo: `foretell.yaml`

Created by `foretell init`. The team fills it in once per robot model.

```yaml
standard: iso3691_4_2023
robot:
  model: "PalletRunner 600"
  type: pallet_mover        # pallet_mover | tugger | cart_mover | forklift_amr | other
  mass_kg: 280
  max_payload_kg: 600
  documented_max_speed_mps: {automatic: 1.2, manual: 0.5}   # from the technical file
  source: "Technical file TF-02 §3.1"
  safety_scanners: ["front: safety laser scanner, PLd", "rear: safety laser scanner, PLd"]
results: ["build/test_results/**/*.xml"]     # JUnit XML globs
block_on: [fail]                             # fail | gap
clauses:
  "4.2":
    applies: true
    evidence:
      - test: "test_braking::test_stop_inside_field*"   # glob, see §2.2
        trust: sim_only            # sim_only | analytic | hardware_witnessed | config
      - config_check: speed_field_bands
        file: config/safety_fields.yaml
        speed_limit: robot.documented_max_speed_mps.automatic
  "4.3":
    applies: true
    evidence:
      - config_check: max_param
        file: config/nav2_params.yaml        # any YAML or JSON file
        key: controller_server.ros__parameters.FollowPath.max_vel_x
        max: robot.documented_max_speed_mps.automatic
  "4.8":
    applies: true
    evidence:
      - test: "test_fields::*"
        trust: config
  "4.9.4": {applies: true, exception: "Handled by site risk assessment per HD-01"}
  "4.10": {applies: false, reason: "No towing function"}
  "6":
    applies: true
    evidence:
      - document: docs/technical_file.md
        section: "3.1 Speeds"
  "A": {applies: true, exception: "Operating zones prepared by site integrator per handover doc HD-01"}
```

### 2.1 `robot:` block

It describes the robot the way its spec sheet does, and the report header shows all of it.

- `model` (string, required) and `type` (required, one of `pallet_mover | tugger | cart_mover | forklift_amr | other`).
- Optional fields: `mass_kg`, `max_payload_kg` (positive numbers); `documented_max_speed_mps` (a mapping from mode name to a positive number, normally `automatic` and `manual`); `source` (string); `safety_scanners` (a list of strings).
- **References.** Wherever a number is expected in a config check (`max`, `speed_limit`), a string `robot.<dotted.path>` is resolved against this block when the config loads. If it doesn't resolve to a number, that is a validation error. The documented speed therefore lives in one place.
- When `max` references `robot.*` and the check has no `source`, its source defaults to `robot.source`.
- **Units.** `max_param` takes an optional `unit:`. Without one, the unit is inferred from a referenced `robot.*` field name (`*_mps` → m/s, `*_kg` → kg, `*_m` → m). If no unit is known, plain numbers are shown, never a guessed unit.
- `csv_delimiter: ","` (default) or `";"`, for teams whose certifier uses Excel set to German or French.

### 2.2 Evidence items

Each item has exactly one of these keys:

- `test: <glob>` with optional `trust` (default `sim_only`). The glob is matched against `classname::name` from JUnit. It also matches when leading dotted parts of the classname are dropped: `test_braking::x` matches `tests.test_braking::x`, and `FieldTest::*` matches gtest/colcon `my_pkg.FieldTest::*`.
- `config_check: max_param` with `file`, `key` (dotted path; numeric segments index lists), `max` (a number or a `robot.*` reference) and optional `source`. Trust is always `config`.
- `config_check: speed_field_bands` with `file`, `speed_limit` (a number or a `robot.*` reference) and optional `source`. Trust is always `analytic`.
- Config checks take no `trust` key; their trust is fixed.
- `document: <path>` with optional `section`. It is listed, not verified.

Trust levels: `sim_only`, `analytic` (a calculation, not a measurement), `hardware_witnessed`, `config`.

### 2.3 Rules

- Any catalogue clause not listed counts as `applies: true` with no evidence, so it shows as a **GAP**.
- `applies: false` requires a `reason`, and cannot list evidence. `reason` is only valid with `applies: false`.
- `exception: "<reason>"` (with `applies: true`) declares the clause as an exception, the way AMR spec sheets declare "ISO 3691-4 with exceptions". It cannot be combined with `applies: false`.
- Tests can also be linked from code with a pytest marker, `@pytest.mark.clause("4.8")` or `@pytest.mark.clause("4.8", trust="analytic")`. Foretell's pytest plugin writes it to JUnit as a property. Non-pytest tests (gtest, launch_testing, colcon) can only be linked through `foretell.yaml`.
- Marker-linked tests count as evidence for clauses not listed in `foretell.yaml`. On `applies: false` clauses they are ignored, and the report notes this.

### 2.4 Sub-clause IDs

Clause keys may be sub-clauses such as `4.9.4` or `4.8.2` even when the catalogue only lists the parent. Validation checks that the nearest catalogue ancestor exists (`4.9.4` → `4.9`). Sub-clauses get their own detail rows and roll up into the parent in the summary (§3.4). Markers may also name sub-clauses.

### 2.5 Validation

Every error is collected and shown at once, each with its path (e.g. `clauses."4.3".evidence[0].max: expected a number or robot.* reference`). Unknown keys are errors. Clause keys must be strings: an unquoted `4.10:` loads in YAML as the number 4.1, so the error says to quote it.

## 3. Evaluation engine: `foretell evaluate`

### 3.1 Inputs

Parse JUnit XML with stdlib `xml.etree`. It must handle pytest, gtest, launch_testing and colcon output. `<error>` and `<failure>` both count as failed. `<skipped>` counts as no evidence.

### 3.2 Built-in config checks

**`max_param`**: reads any YAML or JSON file, looks up a dotted key path and compares the value to `max`. A missing file or key is a FAIL that names which one is missing. The failure message reads like "configured speed 1.3 exceeds documented max 1.2 (Technical file TF-02 §3.1)". The demo uses a Nav2 params file as one example, but nothing is tied to Nav2.

**`speed_field_bands`** (for clauses 4.2 and 4.8): the safety laser scanner switches between protective field sets according to speed. The input is a simple YAML export of the scanner config:

```yaml
# config/safety_fields.yaml
response_time_s: 0.12        # scanner + safety controller
brake_engage_s: 0.08
decel_at_max_payload_mps2: 0.70
tolerance_m: 0.05            # measurement tolerance added to the required distance
bands:
  - {v_max: 0.3, stop_field_m: 0.35}
  - {v_max: 0.8, stop_field_m: 0.80}
  - {v_max: 1.2, stop_field_m: 1.35}
```

It checks:
1. **Coverage.** This uses the *documented* max speed (`speed_limit`), not the configured speed. Configured speed going past the documented max is the job of the `max_param` check on 4.3, so each failure has a single cause. The speed bands are contiguous from 0 up to `speed_limit`, with no speed left without a protective field. Each band covers the speeds above the previous band's `v_max` (or above 0) up to its own `v_max`. The highest `v_max` must be ≥ `speed_limit`. Failure names the uncovered range, e.g. "no protective field covers 1.2–1.3 m/s".
   - Bands may give an optional `v_min`. Without it, a band starts at the previous band's `v_max` (or 0).
   - Bands may overlap, because scanners switch field sets with hysteresis. Only uncovered gaps fail, and the message names the gap, e.g. "no protective field covers 0.8–0.9 m/s". That includes a gap at the top: "no protective field covers 1.2–1.3 m/s".
2. **Stopping distance per band**, at the band's `v_max`: required = v·(response_time_s + brake_engage_s) + v²/(2·decel) + tolerance_m, and required ≤ stop_field_m.

It reports the margin (stop_field_m − required) for each band and says which band fails.

**Suggested fixes**, calculated by the tool (not AI), are given in the JSON details, the comment and the report. Distances are rounded up and speeds rounded down, so a suggestion is never unsafe through rounding.
- **Uncovered speed range:** the minimum stop field for a new field set, i.e. the required distance at the top of the range (`gaps[].min_stop_field_m`). Example: "Fix: add a field set for 1.2–1.3 m/s with stop field ≥ 1.52 m, or keep max speed ≤ 1.2 m/s". The max-speed option is only offered for a gap at the top.
- **Band whose field is too short:** the highest speed its current field supports, from solving the stopping-distance formula for v (`bands[].max_supported_speed_mps`, given for every band). With the demo values, the 1.35 m top field supports up to about 1.21 m/s. Its trust is `analytic`, so a pass still gives NEEDS_HARDWARE ("confirm with a physical stopping test").

### 3.3 Clause status

Rules are applied top to bottom, and the first match wins:

| Status | Rule |
|---|---|
| `N/A` | `applies: false`, with the reason shown |
| `FAIL` | any linked test or check failed. This includes exception clauses, which get the note "clause declared as exception; linked test failed": a declared exception never hides a real failure |
| `EXCEPTION` | `exception:` declared, with its reason shown |
| `GAP` | applies, but no usable evidence: none linked; or every test pattern matched no tests ("pattern matched no tests"); or every linked test was skipped ("all linked tests skipped"); or the only evidence is listed documents whose files don't exist ("listed document not found: docs/x.pdf") |
| `DOC` | only document evidence whose files exist (listed, not verified) |
| `NEEDS_HARDWARE` | passed, and either the route is `sim` and no passed evidence is `hardware_witnessed` (evidence that is only `config`, `sim_only` or `analytic` is not enough), or all passed non-document evidence is `analytic`. Shows "needs hardware witness test" |
| `PASS` | evidence exists and all of it passed. On a `sim`-route clause this needs at least one passed `hardware_witnessed` item; other routes (e.g. 4.3, `config`) can PASS on `config` or test evidence |

Warnings such as "pattern matched no tests" are shown on the clause even when other evidence decides its status.

**Tests reported twice** (e.g. a rerun file): the worse outcome wins. If the outcomes differ, the evidence row gets the note "flaky: outcomes differed across runs".

### 3.4 Sub-clause roll-up

A catalogue clause's summary status is the worst of its own status and its sub-clauses' statuses. The order, worst first, is FAIL > GAP > NEEDS_HARDWARE > DOC > PASS > EXCEPTION > N/A. If the parent has no entry and no marker evidence of its own, but has sub-clauses, its own status is left out of the roll-up rather than counted as a GAP. Detail rows show each sub-clause separately.

### 3.5 Baseline diff, outputs, exit code

1. **Diff against the baseline.** Read `.foretell/baseline.json` (the last report from `main`) and list the clauses whose status changed, e.g. `4.2 NEEDS_HARDWARE → FAIL`. For each, also list the evidence items whose result changed, e.g. `speed_field_bands: pass → fail (no protective field covers 1.2–1.3 m/s)`. A change to a worse status is a **regression**. For this, FAIL > GAP > NEEDS_HARDWARE > DOC > {PASS, EXCEPTION, N/A}: moving between PASS, EXCEPTION and N/A is not a regression. A new row counts as a regression only if it FAILs. The headline count is the number of distinct catalogue clauses with a regression, so a sub-clause and its parent count once. If there is no baseline, or it is unreadable, say so and continue; this is never exit code 2.
2. Write `foretell-report/report.json`, `report.csv`, `report.html` and `comment.md`.
3. **Exit codes:**
   - `0`: no clause has a status in `block_on`.
   - `1`: some clause (summary or sub-clause) has a status in `block_on` (`fail` → FAIL, `gap` → GAP).
   - `2`: evaluation error, so the gate fails closed. Causes:
     - `foretell.yaml` is invalid.
     - A `results` glob matched no files. The message names the glob. This is not an error when `foretell.yaml` and the catalogue have no test-linked evidence (config checks and documents only); markers can only be found in results, so they don't count here.
     - A results file can't be parsed (malformed or truncated). The message names the file.

### 3.5a Needs review: applicability changed

Setting `applies: false` or adding an `exception:` can make a failing clause disappear. These changes are **not** counted as regressions, but they are listed under "Needs review: applicability changed" in the report and the comment, even when nothing regressed:
- any move into N/A or EXCEPTION (including a new sub-clause row declared as an exception);
- any change to the N/A or exception reason text (an added or edited reason; clearing it by moving back to `applies: true` is not listed).

Example: `4.12 PASS → N/A (reason: "EMC handled by supplier") — needs safety review`.

### 3.6 Diff and report stability

- The diff compares only clause statuses and evidence outcomes. Timestamp, commit, branch and test durations are ignored, so re-running the same commit gives no changes.
- `report.json` holds a result and details for every evidence item, not just a status per clause. For `speed_field_bands` that includes every band result. Steps 3 and 5 build on this.
- Everything is sorted: clauses in catalogue order with sub-clauses after their parent, and evidence by key. Repeated runs therefore give the same `report.json` apart from run metadata.

## 4. Evidence report

All outputs show units everywhere (m/s, m, s, kg) and never nest brackets. Example: `configured 1.22 m/s > documented max 1.2 m/s — source: Technical file TF-02 §3.1`.

### 4.1 `report.html`

One self-contained file: light theme, no external requests, works offline and prints cleanly to PDF, because safety leads print it. Jinja2 template; no JS framework; a little vanilla JS to expand rows.

- **Header:**
  - the banner "Pre-assessment evidence — not a certification."
  - the robot: model, type, payload, documented speed per mode with its source, and safety scanners;
  - the standard;
  - "Declared with exceptions: A (…)", with each reason, the way spec sheets do;
  - commit, branch, date and Foretell version.
- **Summary row:** counts per status.
- Directly below, what a reviewer sees first:
  - **Regressed since main:** each clause's status change, with the evidence changes, one per line.
  - **Needs review: applicability changed** (§3.5a).
- **Clause table:** clause, topic, route, status, evidence count, lowest trust level. Sub-clauses are indented under their parent. Click a row to expand it:
  - every evidence item: test name, duration, failure message, file, flaky note;
  - config value vs limit, with its source;
  - document references;
  - N/A or exception reason;
  - for `speed_field_bands`, a band table (speed range, protective field, required stopping distance, margin, ok) with the tightest margin highlighted.
- **GAPs** are grouped as "No evidence yet (N)", split by route (hardware / document / sim / config), so they read as a to-do list rather than a wall of red.

### 4.2 `report.csv`

One row per evidence item. Columns: `clause, parent, topic, route, status, evidence_type, name, result, trust, source, detail, notes, duration_s, commit, report_date, disclaimer`. The last column repeats "Pre-assessment evidence — not a certification." on every row, so the wording travels with a CSV that is shared on its own. Clauses with no evidence get one row with an empty evidence type, so every clause is present. UTF-8 with BOM so Excel opens it correctly, ISO 8601 dates, and no merged or summary rows, so it filters cleanly. Certifiers work in Excel.

### 4.3 `report.json`

The engine's full result (§3.6).

### 4.4 `comment.md`

15 lines or fewer when nothing regressed:
- the headline;
- regressed clauses, each with its evidence changes, one line each. Clauses with the same set of evidence changes share one entry, e.g. `**4.2** Braking system · **4.8** Protective devices: NEEDS_HARDWARE → FAIL`; the report still shows each clause separately. Calculated fixes follow the evidence lines. Runner prefixes such as "AssertionError:", "assert" or "Failure:" are stripped from failure lines in the comment only;
- needs review;
- one line of GAP and NEEDS_HARDWARE counts (NEEDS_HARDWARE left out when it is 0);
- a link to the report artifact;
- the not-a-certification line.

## 5. PR gate (GitHub Action)

`action.yml` is a composite action. It installs Foretell from its own checkout, so the version is pinned by the tag in `uses: <owner>/foretell@vX.Y.Z`. It installs into the runner's current Python, so the pytest marker plugin is active for `results-command`.

**Inputs**
- the inputs requested for this step: `mode` (`pr` | `main`), `config`, `results-command`, `out`, `csv-delimiter`, `python-version`;
- added during the build: `baseline-branch`, `publish-report`, `artifact-name`, `github-token`, `comment-author`, `pip-args`.

**Step order**
1. Set up Python (optional), then install Foretell.
2. Run `results-command` (optional). Its exit code is ignored: failing tests are evidence.
3. `foretell baseline fetch` from the `foretell-baseline` branch.
4. `foretell evaluate`. It records its exit code and never fails the step.
5. `actions/upload-artifact@v4` (`if: always()`), whose `artifact-url` output gives the report link.
6. `foretell ci comment --report-url <artifact-url>` re-renders `comment.md`.
7. `foretell ci post-comment` creates or updates the sticky comment and always writes `$GITHUB_STEP_SUMMARY`.
8. Only in `main` mode: `foretell baseline publish`.
9. Exit with Foretell's exit code.

Only the last step fails the job. The report is uploaded even when the check fails.

**Sticky comment**
- Found by the hidden marker `<!-- foretell -->` **and** the author (`comment-author`, default `github-actions[bot]`), so a person quoting the marker is never edited.
- If there are several, the newest is updated.
- Comments are listed 100 per page, following `Link: rel="next"`.
- Implemented in Python with the standard library (`foretell/github.py`) and unit-tested with a fake HTTP layer.
- A posting failure never fails the job. Causes include a fork PR's read-only token, a network error, or a missing token. The result is always in the job summary.

**Comment content:** see §4.4.

**Permissions**
- PR workflow: `contents: read` and `pull-requests: write`.
- Main workflow: `contents: write`.

**Baseline storage.** The baseline lives on a dedicated `foretell-baseline` branch, holding only `baseline.json`, so it works when main is protected. Nothing is committed to main.
- The push-to-main workflow evaluates main and publishes to that branch, only when results changed. It uses git plumbing (no checkout or worktree) and runs under a `concurrency: foretell-baseline` group.
- It then fails if main itself has a blocking status. The job summary says the change was merged without the check being required.
- The PR workflow fetches the branch. A missing branch means "no baseline yet".

**Fork PRs**
- The self-hosted example only runs for PRs from the same repository: `if: github.event.pull_request.head.repo.full_name == github.repository`.
- The README warns never to use self-hosted runners for fork PRs on public repos.
- The `ubuntu-latest` example has no guard.

**Stable report link (optional).** With `publish-report: true`, `index.html` is also committed to `foretell-baseline` for GitHub Pages. It is off by default because Pages sites are public on most plans.

**Required check.** The job fails when the exit code is 1 or 2. It blocks the merge only if `Foretell` is a required status check in the branch ruleset or protection; the README explains how to set that up.

**What leaves the runner.** Code and test data never leave it. Results are stored only on the team's GitHub: the PR comment, the job summary, the report artifact, the baseline branch, and Pages only if enabled.

Example workflows are in `examples/workflows/`: `foretell-pr.yml` (self-hosted), `foretell-pr-ubuntu.yml`, `foretell-main.yml` and `foretell-main-ubuntu.yml`.

## 6. CLI

```
foretell init                 # writes a foretell.yaml template from the catalogue
foretell evaluate             # steps in §3, writes foretell-report/
foretell baseline update      # copies report.json to .foretell/baseline.json when results changed
foretell catalogue            # prints clauses and routes

# CI helpers used by the action (§5)
foretell baseline fetch       # copies baseline.json from the foretell-baseline branch
foretell baseline publish     # commits the report to the foretell-baseline branch if results changed
foretell ci comment           # re-renders comment.md with the report artifact link
foretell ci post-comment      # creates or updates the sticky PR comment and writes the job summary
```

Uses `argparse`. Dependencies: `pyyaml>=5.4` and `jinja2>=3.0`, kept broad so installing into a team's test environment doesn't conflict with their pins. Python 3.10+. `python -m foretell` also works.

**Exit codes** (shown in `--help`):
- `0`: no clause status is in `block_on`.
- `1`: a clause status is in `block_on`.
- `2`: Foretell could not evaluate. Causes: invalid config, no test results found, an unreadable results file, a usage error, or any unexpected error. A crash never exits 1.

**`foretell init [--config] [--model] [--type] [--force]`**
- Writes a starter file that already validates: the robot block, results glob and `block_on`, plus every catalogue clause and an example of each evidence type, as comments.
- Refuses to overwrite an existing file without `--force` (exit 2).
- Ends by listing the three things to fill in first:
  1. the robot block;
  2. the results glob;
  3. one clause with evidence. The suggested quick win is 4.3 with `max_param`.

**`foretell evaluate [--config] [--out] [--baseline] [--csv-delimiter] [--report-url] [--file-url-base] [--quiet]`**
- Paths in `foretell.yaml` are relative to its folder.
- `--csv-delimiter` overrides `csv_delimiter`.
- On GitHub Actions, file links and the report link are derived from `GITHUB_*` variables unless they are given explicitly.
- It prints a summary ending in a one-line verdict with the exit reason, e.g. `foretell: ❌ 2 clauses regressed · Foretell check failed — exit 1: 4.2, 4.8 are FAIL, and block_on is [fail]`. `--quiet` prints only that line, so CI logs always show why it exited.
- **On exit 2**, it removes any `report.json`, `report.csv` and `report.html` left by a previous run and writes only `comment.md`:
  - a heading: `### ⚠️ Foretell could not evaluate — <reason naming the file, glob or config problem>`;
  - for an invalid config, one line per validator error, each naming the field;
  - a line `Check: <what to check>`, e.g. "did the test step run and write JUnit XML?";
  - the disclaimer.

  The PR gate posts this as the sticky comment, so a previous run's results are never left looking like results for this commit.

**`foretell baseline update [--report] [--baseline] [--force]`**
- Compares statuses, reasons and evidence outcomes with the existing baseline. If only run details changed (timestamp, commit, durations), it writes nothing and prints "Baseline unchanged".
- Otherwise it writes the report plus a `baseline_record` holding the commit, branch and date of the run.
- The comment says `vs baseline from main abc1234`, and the report header says "Baseline: results from main at abc1234 (last commit where results changed)", with the date.

## 7. Demo repo (`../foretell-demo-amr`)

A separate small repo, laid out like a real AMR company's repo, that shows the full flow:

- ROS 2-style layout, framed as "PalletRunner 600 navigation software": an `ament_python` package `palletrunner_nav/`, plus `config/`, `docs/` and `tests/`. Workflows use `Chinmay0003/foretell-mvp@main` (until `v0.1.0` is pushed) on `ubuntu-latest`.
- `.github/CODEOWNERS` assigns `config/safety_fields.yaml`, `docs/` and `foretell.yaml` to a placeholder `@palletrunner/safety-team`. The three lines are commented out, because the team doesn't exist and GitHub would flag them.

- Robot: **PalletRunner 600** pallet mover, 600 kg payload, front and rear safety laser scanners (PLd), documented max speed 1.2 m/s automatic and 0.5 m/s manual.
- `config/nav2_params.yaml` with `max_vel_x: 1.0` (one example of a navigation config).
- `config/safety_fields.yaml` as in §3.2.
- `docs/technical_file.md` holding the documented speeds (TF-02 §3.1).
- `docs/stability_test_report.md` (document evidence for 4.7) and `docs/emc_report.md` (document evidence for 4.12), so the report looks like a company part-way through its assessment rather than 17 empty rows.
- Team tests:
  - `tests/test_braking.py`: the illustrative stand-in. It computes stopping distance analytically, `d = v·t_react + v²/(2·a)`, with payload 600 kg, `a ≈ 0.70 m/s²`, `t_react ≈ 0.2 s` and a protective field of 1.35 m. It is marked `clause("4.2")` and `clause("4.8")`.
  - `tests/test_fields.py`: a simple field-geometry check, linked to 4.8 in `foretell.yaml` with `trust: config` (it checks configured geometry).
  - `tests/test_modes.py`: checks the configured manual-mode speed limit and links to 4.9 with `@pytest.mark.clause("4.9", trust="config")`. 4.9 is a `sim`-route clause, so with no hardware witness test it is NEEDS_HARDWARE (§3.3, r10).
- Expected demo baseline at 1.0 m/s: FAIL 0 · GAP 15 · NEEDS_HARDWARE 3 (4.2, 4.8, 4.9) · DOC 3 · PASS 1 (4.3) · EXCEPTION 1 · N/A 1.
- `foretell.yaml`: 4.10 (towing) is `applies: false`. Annex A is an exception handled by the integrator. `speed_field_bands` is linked to 4.2 and 4.8.
- **Demo PR 1:** raise `max_vel_x` and `documented_max_speed_mps.automatic` to 1.3 without adding a field band. Expected:
  - `speed_field_bands` fails: no protective field covers 1.2–1.3 m/s.
  - `test_braking` fails at 1.3 m/s (needs ~1.47 m vs a 1.35 m field).
  - 4.2 and 4.8 go from NEEDS_HARDWARE to FAIL against the baseline, and the Foretell check fails.
- **Demo PR 2:** raise only `max_vel_x` from 1.0 to 1.22 and leave the documented max at 1.2. Expected:
  - 4.3 FAILS: configured 1.22 exceeds the documented 1.2 (TF-02 §3.1).
  - `test_braking` passes: 0.244 + 1.063 ≈ 1.31 m, inside the 1.35 m field. It reads the configured `max_vel_x`, because teams test the config they actually ship.
  - `speed_field_bands` passes: it checks coverage up to the documented max, and overspeed is the job of the 4.3 check.
  - This isolates "config drifted past the documentation" without a special-case test.

Say clearly in the README that the braking test is an illustrative stand-in, not Foretell's simulation engine. The README also says: "In your repo, make the Foretell check required (branch protection or a ruleset) so a failing check blocks the merge."

Branches: `main` (four commits), `demo/pr1-raise-speed` and `demo/pr2-config-drift` (one commit each).

## 8. Acceptance criteria

- [ ] `foretell evaluate` on the demo repo at 1.0 m/s gives no FAIL clauses and exits 0.
- [ ] Demo PR 1: 4.2 and 4.8 FAIL, exit 1, and the comment headline reads "2 clauses regressed", with both status changes and the evidence that changed.
- [ ] Demo PR 2 (1.22 m/s): only 4.3 FAILS, with the configured-vs-documented message; 4.2 and 4.8 unchanged; exit 1.
- [ ] Clauses with no evidence show as GAP. N/A clauses show their reason. Exceptions show as EXCEPTION, and the header lists them.
- [ ] HTML opens offline as a single file. CSV opens in Excel with correct columns.
- [ ] The sticky comment updates rather than duplicating on a second push.
- [ ] No text from the standard is anywhere in the repo, and "certified" or "compliant" appears nowhere in output.
- [ ] Unit tests cover the JUnit parsing, the status rules (one test per status), both config checks, sub-clause roll-up and the baseline diff.

## Out of scope for v0.1
- Simulation engine and Gazebo or Nav2 adapters
- Change-impact analysis
- Document AI
- Field incidents
- Web dashboard and auth
- Standards other than ISO 3691-4, and robot categories other than AMRs (the schema stays extensible)

## Resolved questions (r3)
1. A failing linked test or check on an exception clause gives FAIL, with the note "clause declared as exception; linked test failed".
2. The demo baseline for 4.2 and 4.8 is NEEDS_HARDWARE, so PR 1 shows `NEEDS_HARDWARE → FAIL`. That is the honest result, because simulation or a calculation is not a hardware test. The comment makes the regression obvious through its headline and the per-evidence changes.
3. 5.1 is added to the catalogue.
4. `test_braking` reads the configured `max_vel_x`. Demo PR 2 uses 1.22 m/s.

## Open questions for later versions
1. **Stale hardware evidence.** `hardware_witnessed` evidence should record the config it was tested at (speed, payload, field set). When the config moves past that, the evidence becomes stale and the clause drops back to NEEDS_HARDWARE. This answers "does this change need a new physical test?". Not in v0.1.
2. **.xlsx export.** An optional export through an `openpyxl` extra would avoid CSV delimiter issues entirely. Until then, `csv_delimiter: ";"` in `foretell.yaml` or `--csv-delimiter` serves Excel set to German or French.
