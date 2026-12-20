"""Evaluation engine: link evidence to clauses, compute statuses, roll up, diff against the baseline."""

from __future__ import annotations

import fnmatch
import json
import os
import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import DISCLAIMER, __version__
from .catalogue import CLAUSE_ID_RE, Catalogue, load_catalogue
from .checks import run_max_param, run_speed_field_bands
from .config import (
    TRUST_LEVELS,
    ClauseConfig,
    DocumentEvidence,
    MaxParamCheck,
    ProjectConfig,
    SpeedFieldBandsCheck,
    TestEvidence,
)
from .junit import TestResult, load_results
from .pytest_plugin import PROPERTY as MARKER_PROPERTY

SCHEMA_VERSION = 1

FAIL, GAP, NEEDS_HARDWARE, DOC, PASS, EXCEPTION, NA = (
    "FAIL", "GAP", "NEEDS_HARDWARE", "DOC", "PASS", "EXCEPTION", "N/A")
# Roll-up order, worst first (spec §3.4).
ROLLUP_ORDER = (FAIL, GAP, NEEDS_HARDWARE, DOC, PASS, EXCEPTION, NA)
# For regressions, PASS / EXCEPTION / N/A are equally "fine": moving between them is not a regression.
_REGRESSION_RANK = {FAIL: 4, GAP: 3, NEEDS_HARDWARE: 2, DOC: 1, PASS: 0, EXCEPTION: 0, NA: 0}
BLOCK_STATUS = {"fail": FAIL, "gap": GAP}
# Lowest to highest (spec §4.1).
TRUST_ORDER = ("analytic", "sim_only", "config", "hardware_witnessed")

NOTE_NEEDS_HARDWARE = "needs hardware witness test"
NOTE_NO_MATCH = "pattern matched no tests"
NOTE_ALL_SKIPPED = "all linked tests skipped"
NOTE_NO_EVIDENCE = "no evidence linked"
NOTE_DOC_MISSING = "listed document not found"
NOTE_FLAKY = "flaky: outcomes differed across runs"


class EvaluationError(Exception):
    """The evaluation could not run (exit code 2)."""


# ---------------------------------------------------------------- data structures


@dataclass
class EvidenceResult:
    key: str  # stable id used by the baseline diff
    kind: str  # test | max_param | speed_field_bands | document
    name: str
    outcome: str  # pass | fail | skipped | no_match | listed
    trust: str | None = None
    message: str = ""
    source: str | None = None
    linked_by: str = "foretell.yaml"  # or "marker"
    details: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)  # e.g. NOTE_FLAKY

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "kind": self.kind, "name": self.name, "outcome": self.outcome,
                "trust": self.trust, "message": self.message, "source": self.source,
                "linked_by": self.linked_by, "notes": self.notes, "details": self.details}


@dataclass
class ClauseResult:
    id: str
    catalogue_id: str
    topic: str
    route: str
    status: str  # summary status (rolled up for catalogue clauses with sub-clauses)
    own_status: str | None  # None when left out of the roll-up (§3.4)
    applies: bool = True
    reason: str | None = None  # N/A reason
    exception: str | None = None
    notes: list[str] = field(default_factory=list)
    evidence: list[EvidenceResult] = field(default_factory=list)

    @property
    def is_subclause(self) -> bool:
        return self.id != self.catalogue_id

    @property
    def trust_levels(self) -> list[str]:
        return sorted({e.trust for e in self.evidence if e.trust})

    @property
    def lowest_trust(self) -> str | None:
        """Lowest trust among the evidence present; "document" when only documents; None when nothing."""
        present = [e for e in self.evidence if e.outcome not in ("no_match", "missing")]
        trusts = [e.trust for e in present if e.trust]
        if trusts:
            return min(trusts, key=TRUST_ORDER.index)
        return "document" if any(e.kind == "document" for e in present) else None

    @property
    def evidence_count(self) -> int:
        return sum(1 for e in self.evidence if e.outcome not in ("no_match", "missing"))

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "parent": self.catalogue_id, "is_subclause": self.is_subclause,
                "topic": self.topic, "route": self.route, "status": self.status,
                "own_status": self.own_status, "applies": self.applies, "reason": self.reason,
                "exception": self.exception, "notes": self.notes, "evidence_count": self.evidence_count,
                "trust_levels": self.trust_levels, "lowest_trust": self.lowest_trust, "evidence": [e.to_dict() for e in self.evidence]}


@dataclass
class EvidenceChange:
    key: str
    name: str
    before: str | None  # outcome, None if new
    after: str | None  # outcome, None if removed
    message: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"key": self.key, "name": self.name, "before": self.before, "after": self.after,
                "message": self.message}


@dataclass
class Change:
    clause_id: str
    catalogue_id: str
    before: str | None  # None if the row is new
    after: str | None  # None if the row was removed
    regression: bool
    evidence_changes: list[EvidenceChange] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"clause": self.clause_id, "parent": self.catalogue_id, "before": self.before,
                "after": self.after, "regression": self.regression,
                "evidence_changes": [e.to_dict() for e in self.evidence_changes]}


@dataclass
class ReviewItem:
    """A change that can hide a problem: kept out of the regression count, but shown for safety review."""
    clause_id: str
    catalogue_id: str
    before: str | None
    after: str | None
    before_reason: str | None
    after_reason: str | None
    why: str  # "moved to N/A" | "moved to EXCEPTION" | "reason changed"

    def to_dict(self) -> dict[str, Any]:
        return {"clause": self.clause_id, "parent": self.catalogue_id, "before": self.before,
                "after": self.after, "before_reason": self.before_reason,
                "after_reason": self.after_reason, "why": self.why}


@dataclass
class Report:
    standard_key: str
    standard_name: str
    robot: dict[str, Any]
    block_on: list[str]
    clauses: list[ClauseResult]
    generated_at: str = ""
    commit: str | None = None
    branch: str | None = None
    baseline_found: bool = False
    baseline_commit: str | None = None  # main commit whose results the baseline holds
    baseline_date: str | None = None
    changes: list[Change] = field(default_factory=list)
    needs_review: list[ReviewItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    @property
    def summary_rows(self) -> list[ClauseResult]:
        return [c for c in self.clauses if not c.is_subclause]

    @property
    def counts(self) -> dict[str, int]:
        counts = {s: 0 for s in (PASS, FAIL, NEEDS_HARDWARE, DOC, GAP, EXCEPTION, NA)}
        for c in self.summary_rows:
            counts[c.status] += 1
        return counts

    @property
    def declared_exceptions(self) -> list[str]:
        return [c.id for c in self.clauses if c.exception]

    @property
    def regressed_count(self) -> int:
        """Distinct catalogue clauses with a regression (a sub-clause and its parent count once)."""
        return len({ch.catalogue_id for ch in self.changes if ch.regression})

    @property
    def exit_code(self) -> int:
        blocking = {BLOCK_STATUS[b] for b in self.block_on}
        return 1 if any(c.status in blocking for c in self.clauses) else 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "foretell_version": __version__,
            "disclaimer": DISCLAIMER,
            "standard": {"key": self.standard_key, "name": self.standard_name},
            "robot": self.robot,
            "run": {"generated_at": self.generated_at, "commit": self.commit, "branch": self.branch},
            "block_on": self.block_on,
            "exit_code": self.exit_code,
            "summary": self.counts,
            "declared_exceptions": self.declared_exceptions,
            "baseline": {"found": self.baseline_found, "commit": self.baseline_commit, "date": self.baseline_date},
            "regressed_count": self.regressed_count,
            "changes": [c.to_dict() for c in self.changes],
            "needs_review": [r.to_dict() for r in self.needs_review],
            "warnings": self.warnings,
            "clauses": [c.to_dict() for c in self.clauses],
        }


# ---------------------------------------------------------------- matching and markers


def matches(pattern: str, test_id: str) -> bool:
    """Glob on "classname::name". Also tries the id with leading dotted classname parts removed,
    so "test_braking::x" matches "tests.test_braking::x" and "FieldTest::*" matches "my_pkg.FieldTest::y"."""
    if fnmatch.fnmatchcase(test_id, pattern):
        return True
    classname, sep, name = test_id.partition("::")
    if not sep:
        return False
    parts = classname.split(".")
    for i in range(1, len(parts)):
        if fnmatch.fnmatchcase(".".join(parts[i:]) + "::" + name, pattern):
            return True
    return False


def parse_marker(value: str) -> tuple[str, str | None, str | None]:
    """'4.8' or '4.8;trust=analytic' -> (clause_id, trust, error)."""
    clause_id, _, rest = value.partition(";")
    clause_id = clause_id.strip()
    trust = None
    if rest:
        k, _, v = rest.partition("=")
        if k.strip() != "trust":
            return clause_id, None, f"unknown marker option {rest!r}"
        trust = v.strip()
        if trust not in TRUST_LEVELS:
            return clause_id, None, f"unknown trust {trust!r} (expected one of {', '.join(TRUST_LEVELS)})"
    if not CLAUSE_ID_RE.match(clause_id):
        return clause_id, None, f"{clause_id!r} is not a clause id"
    return clause_id, trust, None


_TEST_RANK = {"fail": 2, "pass": 1, "skipped": 0}

_OUTCOME = {"passed": "pass", "failed": "fail", "skipped": "skipped"}


def _test_evidence(r: TestResult, trust: str, linked_by: str, pattern: str | None) -> EvidenceResult:
    details: dict[str, Any] = {"test_id": r.id, "duration_s": r.duration_s, "file": r.file, "line": r.line,
                               "junit_file": r.junit_file}
    if pattern is not None:
        details["pattern"] = pattern
    if r.outcome == "failed":
        details["failure"] = r.details[:4000]
    return EvidenceResult(key=f"test:{r.id}", kind="test", name=r.id, outcome=_OUTCOME[r.outcome],
                          trust=trust, message=r.message, linked_by=linked_by, details=details)


# ---------------------------------------------------------------- status rules


def clause_status(applies: bool, exception: str | None, route: str,
                  evidence: list[EvidenceResult]) -> tuple[str, list[str]]:
    """Status of one clause or sub-clause row from its own evidence (spec §3.3)."""
    notes: list[str] = []
    if not applies:
        return NA, notes

    for e in evidence:
        if e.outcome == "no_match":
            notes.append(f"{NOTE_NO_MATCH}: {e.name}")
        elif e.outcome == "missing":
            notes.append(e.message)

    failed = [e for e in evidence if e.outcome == "fail"]
    if failed:
        if exception:
            what = "test" if any(e.kind == "test" for e in failed) else "check"
            notes.insert(0, f"clause declared as exception; linked {what} failed")
        return FAIL, notes

    if exception:
        return EXCEPTION, notes

    tests = [e for e in evidence if e.kind == "test" and e.outcome != "no_match"]
    usable = [e for e in evidence if e.outcome in ("pass", "listed")]
    if tests and all(e.outcome == "skipped" for e in tests):
        notes.append(NOTE_ALL_SKIPPED)
    if not usable:
        if not evidence:
            notes.append(NOTE_NO_EVIDENCE)
        return GAP, notes

    passed = [e for e in usable if e.outcome == "pass"]
    if not passed:
        return DOC, notes

    trusts = {e.trust for e in passed}
    # Sim-route clauses are about behaviour on the robot: only a hardware witness test can PASS them.
    # On other routes, config or test evidence can PASS; a calculation alone (analytic) never does.
    if (route == "sim" and "hardware_witnessed" not in trusts) or trusts == {"analytic"}:
        notes.append(NOTE_NEEDS_HARDWARE)
        return NEEDS_HARDWARE, notes
    return PASS, notes


def rollup(statuses: list[str]) -> str:
    return min(statuses, key=ROLLUP_ORDER.index)


# ---------------------------------------------------------------- evaluation


def _clause_sort_key(clause_id: str) -> tuple:
    return tuple((0, int(p), "") if p.isdigit() else (1, 0, p) for p in clause_id.split("."))


def _evidence_for(cfg: ClauseConfig | None, marker_links: list[tuple[TestResult, str | None]],
                  results: list[TestResult], root: Path) -> list[EvidenceResult]:
    items: dict[str, EvidenceResult] = {}

    def add(e: EvidenceResult) -> None:
        old = items.get(e.key)
        if old is None:
            items[e.key] = e
        elif e.kind == "test" and e.outcome != old.outcome:
            # Same test id reported twice with different outcomes (e.g. a rerun file):
            # the worse outcome wins, the trust and link of the first entry are kept,
            # and the row is marked flaky.
            if _TEST_RANK.get(e.outcome, -1) > _TEST_RANK.get(old.outcome, -1):
                e.trust, e.linked_by, e.notes = old.trust, old.linked_by, old.notes
                items[e.key] = e
            kept = items[e.key]
            if NOTE_FLAKY not in kept.notes:
                kept.notes.append(NOTE_FLAKY)

    if cfg is not None:
        for ev in cfg.evidence:
            if isinstance(ev, TestEvidence):
                hits = [r for r in results if matches(ev.pattern, r.id)]
                if not hits:
                    add(EvidenceResult(key=f"pattern:{ev.pattern}", kind="test", name=ev.pattern,
                                       outcome="no_match", trust=ev.trust, message=NOTE_NO_MATCH,
                                       details={"pattern": ev.pattern}))
                for r in hits:
                    add(_test_evidence(r, ev.trust, "foretell.yaml", ev.pattern))
            elif isinstance(ev, MaxParamCheck):
                res = run_max_param(ev, root)
                add(EvidenceResult(key=f"max_param:{ev.file}:{ev.key}", kind="max_param",
                                   name=f"max_param {ev.key.split('.')[-1]}", outcome=res.outcome,
                                   trust=ev.trust, message=res.message, source=ev.source, details=res.details))
            elif isinstance(ev, SpeedFieldBandsCheck):
                res = run_speed_field_bands(ev, root)
                add(EvidenceResult(key=f"speed_field_bands:{ev.file}", kind="speed_field_bands",
                                   name="speed_field_bands", outcome=res.outcome, trust=ev.trust,
                                   message=res.message, source=ev.source, details=res.details))
            elif isinstance(ev, DocumentEvidence):
                exists = (root / ev.path).is_file()
                # A listed document that doesn't exist is not evidence: outcome "missing" -> GAP.
                msg = "listed, not verified" if exists else f"{NOTE_DOC_MISSING}: {ev.path}"
                name = ev.path + (f" §{ev.section}" if ev.section else "")
                add(EvidenceResult(key=f"document:{ev.path}#{ev.section or ''}", kind="document", name=name,
                                   outcome="listed" if exists else "missing", message=msg,
                                   details={"path": ev.path, "section": ev.section, "exists": exists}))

    # Markers come second: when foretell.yaml links the same test, its trust wins.
    for r, trust in marker_links:
        key = f"test:{r.id}"
        if key not in items:
            add(_test_evidence(r, trust or "sim_only", "marker", None))

    return sorted(items.values(), key=lambda e: e.key)


def evaluate(config: ProjectConfig, root: str | Path, *, catalogue: Catalogue | None = None,
             results: list[TestResult] | None = None, baseline: dict | None = None,
             git: dict[str, str | None] | None = None, now: datetime | None = None) -> Report:
    """Run the evaluation. Raises EvaluationError / ResultsError for exit-code-2 problems."""
    root = Path(root)
    catalogue = catalogue or load_catalogue(config.standard)
    warnings: list[str] = []

    if results is None:
        needs_tests = any(isinstance(ev, TestEvidence) for c in config.clauses.values() for ev in c.evidence)
        results, w = load_results(config.results, root, require=needs_tests)
        warnings += w

    # Marker links: clause id -> [(test, trust)]
    markers: dict[str, list[tuple[TestResult, str | None]]] = {}
    for r in results:
        for name, value in r.properties:
            if name != MARKER_PROPERTY:
                continue
            cid, trust, err = parse_marker(value)
            if err:
                warnings.append(f"{r.id}: ignored clause marker {value!r}: {err}")
            elif catalogue.ancestor(cid) is None:
                warnings.append(f"{r.id}: ignored clause marker {cid!r}: no such clause in {catalogue.standard}")
            else:
                markers.setdefault(cid, []).append((r, trust))

    # Rows: every catalogue clause, every configured sub-clause, every marker-only sub-clause.
    sub_ids: dict[str, set[str]] = {}
    for cid in list(config.clauses) + list(markers):
        parent = catalogue.ancestor(cid)
        if parent is not None and cid != parent:
            sub_ids.setdefault(parent, set()).add(cid)

    rows: list[ClauseResult] = []
    for cat_id, clause in catalogue.clauses.items():
        own = _row(cat_id, cat_id, clause, config.clauses.get(cat_id), markers.get(cat_id, []), results, root)
        subs = [_row(sid, cat_id, clause, config.clauses.get(sid), markers.get(sid, []), results, root)
                for sid in sorted(sub_ids.get(cat_id, ()), key=_clause_sort_key)]
        if subs:
            own_counts = cat_id in config.clauses or bool(markers.get(cat_id))
            if not own_counts:
                own.own_status = None
                own.notes = [n for n in own.notes if n != NOTE_NO_EVIDENCE]
            statuses = ([own.own_status] if own.own_status else []) + [s.status for s in subs]
            own.status = rollup(statuses)
        rows.append(own)
        rows.extend(subs)

    git = git if git is not None else git_info(root)
    now = now or datetime.now(timezone.utc)
    report = Report(standard_key=catalogue.name, standard_name=catalogue.standard,
                    robot=_robot_dict(config), block_on=list(config.block_on), clauses=rows,
                    generated_at=now.isoformat(timespec="seconds"), commit=git.get("commit"),
                    branch=git.get("branch"), warnings=warnings)
    if baseline is not None:
        report.baseline_found = True
        record = baseline.get("baseline_record") or {}
        run_info = baseline.get("run") or {}
        report.baseline_commit = record.get("commit") or run_info.get("commit")
        report.baseline_date = record.get("date") or run_info.get("generated_at")
        report.changes = diff(baseline, report)
        report.needs_review = applicability_changes(baseline, report)
    return report


def _row(row_id: str, cat_id: str, clause, cfg: ClauseConfig | None,
         marker_links, results, root: Path) -> ClauseResult:
    applies = cfg.applies if cfg else True
    exception = cfg.exception if cfg else None
    if not applies:
        evidence: list[EvidenceResult] = []
        notes = []
        if marker_links:
            n = len({r.id for r, _ in marker_links})
            notes.append(f"{n} test{'s' if n != 1 else ''} linked by marker ignored (applies: false)")
    else:
        evidence = _evidence_for(cfg, marker_links, results, root)
        notes = []
    status, status_notes = clause_status(applies, exception, clause.route, evidence)
    return ClauseResult(id=row_id, catalogue_id=cat_id, topic=clause.topic, route=clause.route,
                        status=status, own_status=status, applies=applies,
                        reason=cfg.reason if cfg else None, exception=exception,
                        notes=status_notes + notes, evidence=evidence)


def _robot_dict(config: ProjectConfig) -> dict[str, Any]:
    r = config.robot
    return {"model": r.model, "type": r.type, "mass_kg": r.mass_kg, "max_payload_kg": r.max_payload_kg,
            "documented_max_speed_mps": dict(r.documented_max_speed_mps), "source": r.source,
            "safety_scanners": list(r.safety_scanners)}


# ---------------------------------------------------------------- baseline diff


def load_baseline(path: str | Path) -> tuple[dict | None, str | None]:
    """Returns (baseline, warning). A missing or unreadable baseline never stops the evaluation."""
    path = Path(path)
    if not path.is_file():
        return None, None  # first run: the report and comment say "no baseline from main yet"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        return None, f"baseline {path} is unreadable ({e}); changes since main are not shown"
    if not isinstance(data, dict) or data.get("schema_version") != SCHEMA_VERSION or not isinstance(data.get("clauses"), list):
        return None, f"baseline {path} has an unsupported format; changes since main are not shown"
    return data, None


def is_regression(before: str | None, after: str | None) -> bool:
    if after is None:
        return False
    if before is None:
        return after == FAIL
    return _REGRESSION_RANK[after] > _REGRESSION_RANK[before]


def diff(baseline: dict, report: Report) -> list[Change]:
    """Status and evidence-outcome changes only; run metadata and durations are ignored."""
    old_rows = {r["id"]: r for r in baseline.get("clauses", []) if isinstance(r, dict) and "id" in r}
    new_rows = {r.id: r for r in report.clauses}
    changes: list[Change] = []

    order = [r.id for r in report.clauses] + sorted(set(old_rows) - set(new_rows), key=_clause_sort_key)
    for cid in order:
        old, new = old_rows.get(cid), new_rows.get(cid)
        before = old.get("status") if old else None
        after = new.status if new else None
        if before == after:
            continue
        old_ev = {e["key"]: e for e in (old or {}).get("evidence", []) if isinstance(e, dict) and "key" in e}
        new_ev = {e.key: e for e in (new.evidence if new else [])}
        ev_changes = []
        for key in sorted(set(old_ev) | set(new_ev)):
            o, n = old_ev.get(key), new_ev.get(key)
            ob, na = (o or {}).get("outcome"), (n.outcome if n else None)
            if ob != na:
                ev_changes.append(EvidenceChange(key=key, name=n.name if n else (o or {}).get("name", key),
                                                 before=ob, after=na,
                                                 message=n.message if n else (o or {}).get("message", "")))
        cat_id = new.catalogue_id if new else old.get("parent", cid)
        changes.append(Change(cid, cat_id, before, after, is_regression(before, after), ev_changes))
    return changes


def applicability_changes(baseline: dict, report: Report) -> list[ReviewItem]:
    """Moves into N/A or EXCEPTION, and edits to the N/A or exception reason.

    These can hide a problem (a FAIL that becomes N/A no longer blocks), so they are listed
    for safety review even though they are not regressions.
    """
    old_rows = {r["id"]: r for r in baseline.get("clauses", []) if isinstance(r, dict) and "id" in r}
    items: list[ReviewItem] = []
    for new in report.clauses:
        old = old_rows.get(new.id) or {}
        before = old.get("status")
        old_reason = old.get("reason") or old.get("exception")
        new_reason = new.reason or new.exception
        why = None
        if new.status in (NA, EXCEPTION) and before != new.status:
            why = f"moved to {new.status}"
        elif old and new_reason and old_reason != new_reason:
            # A reason added or edited. Clearing one (N/A -> applies) is not a review item.
            why = "reason changed"
        if why:
            items.append(ReviewItem(new.id, new.catalogue_id, before, new.status, old_reason, new_reason, why))
    return items


def results_signature(d: dict) -> list:
    """What the baseline diff looks at: statuses, reasons and evidence outcomes, not run metadata
    (timestamp, commit, durations). Two reports with the same signature give no changes."""
    return [(c["id"], c["status"], c.get("reason"), c.get("exception"),
             sorted((e["key"], e["outcome"]) for e in c.get("evidence", [])))
            for c in d.get("clauses", [])]


# ---------------------------------------------------------------- git info


def git_info(root: str | Path) -> dict[str, str | None]:
    """Commit and branch. Uses the GitHub Actions environment when present (the PR head, not the
    merge commit), otherwise git. Never fails: unknown values are None."""
    commit = branch = None
    event_path = os.environ.get("GITHUB_EVENT_PATH")
    if event_path:
        try:
            event = json.loads(Path(event_path).read_text(encoding="utf-8"))
            head = (event.get("pull_request") or {}).get("head") or {}
            commit, branch = head.get("sha"), head.get("ref")
        except (OSError, ValueError, AttributeError):
            pass
    commit = commit or os.environ.get("GITHUB_SHA")
    branch = branch or os.environ.get("GITHUB_HEAD_REF") or os.environ.get("GITHUB_REF_NAME")

    def git(*args: str) -> str | None:
        try:
            out = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return None
        return (out.stdout.strip() or None) if out.returncode == 0 else None

    commit = commit or git("rev-parse", "HEAD")
    if not branch:
        b = git("rev-parse", "--abbrev-ref", "HEAD")
        branch = b if b != "HEAD" else None
    return {"commit": commit, "branch": branch}
