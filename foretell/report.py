"""Evidence report outputs: report.json, report.csv, report.html, comment.md (spec §4).

Everything renders from the report dict (Report.to_dict()), so a report.json can be re-rendered later.
"""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jinja2 import Environment, PackageLoader, select_autoescape

from . import DISCLAIMER
from . import format as fmt
from .checks import round_down, round_up
from .engine import Report

COMMENT_MARKER = "<!-- foretell -->"
COMMENT_MAX_LINES_CALM = 15  # when nothing regressed (spec §4.4)
MAIN_NOTE = ("**This result is on main.** A clause in block_on was merged without the Foretell check being "
             "required. Make `Foretell` a required status check (README: making the check required).")
CSV_COLUMNS = ("clause", "parent", "topic", "route", "status", "evidence_type", "name", "result", "trust",
               "source", "detail", "notes", "duration_s", "commit", "report_date", "disclaimer")


def write_outputs(report: Report | dict, out_dir: str | Path = "foretell-report", *,
                  report_url: str | None = None, csv_delimiter: str = ",",
                  file_url_base: str | None = None) -> dict[str, Path]:
    d = report.to_dict() if isinstance(report, Report) else report
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    paths = {
        "json": out / "report.json",
        "csv": out / "report.csv",
        "html": out / "report.html",
        "comment": out / "comment.md",
    }
    paths["json"].write_text(render_json(d), encoding="utf-8")
    # utf-8-sig writes the BOM so Excel detects UTF-8; newline="" keeps the csv module's CRLF.
    with open(paths["csv"], "w", encoding="utf-8-sig", newline="") as f:
        f.write(render_csv(d, delimiter=csv_delimiter))
    paths["html"].write_text(render_html(d, file_url_base=file_url_base), encoding="utf-8")
    paths["comment"].write_text(render_comment(d, report_url=report_url), encoding="utf-8")
    return paths


# ---------------------------------------------------------------- JSON


def render_json(d: dict) -> str:
    return json.dumps(d, indent=2, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------- CSV


def _csv_safe(value: Any) -> Any:
    """Stop spreadsheet formula injection: text starting with = + - @ gets a leading apostrophe.
    Plain numbers (including negative ones) are left alone."""
    if not isinstance(value, str) or not value or value[0] not in "=+-@\t\r":
        return value
    try:
        float(value)
        return value
    except ValueError:
        return "'" + value


def csv_rows(d: dict) -> list[dict[str, Any]]:
    commit = d["run"].get("commit") or ""
    date = d["run"].get("generated_at") or ""
    rows: list[dict[str, Any]] = []
    for c in d["clauses"]:
        base = {"clause": c["id"], "parent": c["parent"], "topic": c["topic"], "route": c["route"],
                "status": c["status"], "commit": commit, "report_date": date,
                "disclaimer": DISCLAIMER}
        clause_notes = list(c["notes"])
        if c.get("reason"):
            clause_notes.insert(0, f"N/A: {c['reason']}")
        if c.get("exception"):
            clause_notes.insert(0, f"Exception: {c['exception']}")
        evidence = c["evidence"]
        if not evidence:
            rows.append({**base, "evidence_type": "", "name": "", "result": "", "trust": "", "source": "",
                         "detail": "", "notes": "; ".join(clause_notes), "duration_s": ""})
            continue
        for ev in evidence:
            dur = ev["details"].get("duration_s") if ev["kind"] == "test" else None
            rows.append({**base, "evidence_type": ev["kind"], "name": ev["name"], "result": ev["outcome"],
                         "trust": ev.get("trust") or "", "source": ev.get("source") or "",
                         "detail": ev.get("message") or "", "notes": "; ".join(clause_notes + ev.get("notes", [])),
                         "duration_s": "" if dur is None else dur})
    return rows


def render_csv(d: dict, delimiter: str = ",") -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, delimiter=delimiter, lineterminator="\r\n")
    w.writeheader()
    for row in csv_rows(d):
        w.writerow({k: _csv_safe(v) for k, v in row.items()})
    return buf.getvalue()


# ---------------------------------------------------------------- HTML


_env = Environment(loader=PackageLoader("foretell", "templates"), autoescape=select_autoescape(["html", "j2"]),
                   trim_blocks=True, lstrip_blocks=True)
_env.filters.update(num=fmt.num, unit=fmt.unit, metres=fmt.metres, seconds=fmt.seconds,
                    date=fmt.date_display, sha=fmt.short_sha,
                    ceil2=lambda x: f"{round_up(x):.2f}", floor2=lambda x: f"{round_down(x):.2f}")


def _tightest_band(ev: dict) -> int | None:
    bands = ev["details"].get("bands") or []
    if not bands:
        return None
    return min(bands, key=lambda b: b["margin_m"])["band"]


def html_view(d: dict, file_url_base: str | None = None) -> dict[str, Any]:
    clauses = d["clauses"]
    gaps_by_route: dict[str, list[dict]] = {r: [] for r in fmt.ROUTE_ORDER}
    for c in clauses:
        if c["status"] == "GAP":
            gaps_by_route.setdefault(c["route"], []).append(c)
    regressions = [ch for ch in d["changes"] if ch["regression"]]
    other_changes = [ch for ch in d["changes"] if not ch["regression"]]
    topics = {c["id"]: c["topic"] for c in clauses}
    tightest = {}
    for c in clauses:
        for ev in c["evidence"]:
            if ev["kind"] == "speed_field_bands":
                tightest[ev["key"] + "@" + c["id"]] = _tightest_band(ev)
    return {
        "d": d,
        "disclaimer": DISCLAIMER,
        "robot_type": fmt.ROBOT_TYPE_LABELS.get(d["robot"]["type"], d["robot"]["type"]),
        "exceptions": [(c["id"], c["exception"]) for c in clauses if c.get("exception")],
        "status_order": ("FAIL", "GAP", "NEEDS_HARDWARE", "DOC", "PASS", "EXCEPTION", "N/A"),
        "regressions": regressions,
        "other_changes": other_changes,
        "topics": topics,
        "gaps_by_route": [(r, gaps_by_route[r]) for r in gaps_by_route if gaps_by_route[r]],
        "gap_total": sum(len(v) for v in gaps_by_route.values()),
        "trust_legend": fmt.TRUST_LEGEND,
        "tightest": tightest,
        "file_url_base": file_url_base.rstrip("/") if file_url_base else None,
        "fixes": {c["id"]: [f for ev in c["evidence"] for f in (ev["details"].get("fixes") or [])] for c in clauses},
        "change_line": lambda ch: fmt.evidence_change_line(ch, short=False),
        "review_line": fmt.review_line,
        "status_change": fmt.status_change,
        "headline": headline(d),
    }


def render_html(d: dict, file_url_base: str | None = None) -> str:
    return _env.get_template("report.html.j2").render(**html_view(d, file_url_base))


# ---------------------------------------------------------------- comment.md


@dataclass
class RegressionGroup:
    """Regressed clauses that share the same evidence changes (spec §4.4)."""
    clauses: list[tuple[str, str, str]]  # (clause id, short topic, status change)
    evidence_lines: list[str]
    more_evidence: int
    fixes: list[str]

    def head(self, bold: bool) -> str:
        b = (lambda x: f"**{x}**") if bold else (lambda x: x)
        transitions = {t for _, _, t in self.clauses}
        if len(transitions) == 1:
            return " · ".join(f"{b(cid)} {topic}" for cid, topic, _ in self.clauses) + f": {transitions.pop()}"
        return " · ".join(f"{b(cid)} {topic} ({t})" for cid, topic, t in self.clauses)


def _fixes_for(row: dict | None, ev_key: str) -> list[str]:
    for ev in (row or {}).get("evidence", []):
        if ev["key"] == ev_key:
            return list(ev["details"].get("fixes") or [])
    return []


def regression_groups(d: dict) -> list[RegressionGroup]:
    rows = {c["id"]: c for c in d["clauses"]}
    grouped: dict[tuple, list[dict]] = {}
    for ch in d["changes"]:
        if not ch["regression"]:
            continue
        ev_key = tuple((e["key"], e["before"], e["after"], e["message"]) for e in ch["evidence_changes"])
        grouped.setdefault(ev_key or ("no-evidence-change", ch["clause"]), []).append(ch)
    out = []
    for chs in grouped.values():
        evs = chs[0]["evidence_changes"]
        fixes: list[str] = []
        for ec in evs:
            if ec["after"] == "fail":
                for f in _fixes_for(rows.get(chs[0]["clause"]), ec["key"]):
                    if f not in fixes:
                        fixes.append(f)
        out.append(RegressionGroup(
            clauses=[(c["clause"], fmt.short_topic(rows.get(c["clause"], {}).get("topic", "")),
                      fmt.status_change(c["before"], c["after"])) for c in chs],
            evidence_lines=[fmt.evidence_change_line(ec) for ec in evs[:5]],
            more_evidence=max(0, len(evs) - 5),
            fixes=fixes))
    return out


def headline(d: dict) -> str:
    failing = [c for c in d["clauses"] if not c["is_subclause"] and c["status"] == "FAIL"]
    n_reg = d["regressed_count"]
    if n_reg:
        text = f"{'❌' if d['exit_code'] == 1 else '⚠️'} {fmt.plural(n_reg, 'clause')} regressed"
    elif failing:
        text = f"❌ {fmt.plural(len(failing), 'clause')} failing"
    else:
        # Don't show a bare green tick when clauses have no evidence (spec §4.4).
        summary = [c for c in d["clauses"] if not c["is_subclause"]]
        applicable = [c for c in summary if c["status"] not in ("N/A", "EXCEPTION")]
        gaps = [c for c in applicable if c["status"] == "GAP"]
        if applicable and len(gaps) == len(applicable):
            text = f"⚠️ No evidence yet for {fmt.plural(len(gaps), 'clause')} — add evidence in foretell.yaml"
        elif gaps:
            has = "has" if len(gaps) == 1 else "have"
            text = f"✅ No failing clauses · {fmt.plural(len(gaps), 'clause')} {has} no evidence yet"
        else:
            text = "✅ No failing clauses"
    if d["exit_code"] == 1:
        # Foretell can't tell whether branch protection makes this check required, so it never
        # claims the merge is blocked.
        text += " · Foretell check failed"
    return text


def baseline_phrase(d: dict) -> str:
    if not d["baseline"]["found"]:
        return "no baseline from main yet, so changes are not shown"
    sha = d["baseline"].get("commit")
    return f"vs baseline from main `{fmt.short_sha(sha)}`" if sha else "vs baseline from main"


def exit_reason(d: dict) -> str:
    """One line that says why the run exited the way it did (spec: CI logs always show why)."""
    blocking = {"fail": "FAIL", "gap": "GAP"}
    statuses = [blocking[b] for b in d["block_on"]]
    hits = [c["id"] for c in d["clauses"] if c["status"] in statuses]
    if d["exit_code"] == 1:
        shown = ", ".join(hits[:8]) + (f" and {len(hits) - 8} more" if len(hits) > 8 else "")
        which = "/".join(sorted({c["status"] for c in d["clauses"] if c["id"] in hits}))
        return f"exit 1: {shown} {'is' if len(hits) == 1 else 'are'} {which}, and block_on is [{', '.join(d['block_on'])}]"
    return f"exit 0: no clause is {' or '.join(statuses)} (block_on is [{', '.join(d['block_on'])}])"


def _comment_lines(d: dict, report_url: str | None, cap: int, context: str = "pr") -> list[str]:
    counts = d["summary"]
    regressed_parents = {ch["parent"] for ch in d["changes"] if ch["regression"]}
    failing = [c for c in d["clauses"] if not c["is_subclause"] and c["status"] == "FAIL"]
    still_failing = [c for c in failing if c["id"] not in regressed_parents]

    meta = (f"{d['robot']['model']} · {d['standard']['name']} · commit `{fmt.short_sha(d['run'].get('commit'))}`"
            f" · {baseline_phrase(d)}")
    lines = [COMMENT_MARKER, f"### {headline(d)}", meta]
    if context == "main" and d["exit_code"] == 1:
        lines += ["", MAIN_NOTE]

    def section(title: str, items: list[str]) -> None:
        if not items:
            return
        lines.append("")
        lines.append(f"**{title}**")
        lines.extend(items[:cap])
        if len(items) > cap:
            lines.append(f"- …and {len(items) - cap} more in the report")

    groups = regression_groups(d)
    if groups:
        lines.append("")
        lines.append("**Regressed since main**")
        for g in groups[:10]:
            lines.append(f"- {g.head(bold=True)}")
            lines.extend(f"  - {e}" for e in g.evidence_lines)
            if g.more_evidence:
                lines.append(f"  - …and {g.more_evidence} more evidence changes")
            lines.extend(f"  - {f}" for f in g.fixes)
        if len(groups) > 10:
            lines.append(f"- …and {len(groups) - 10} more in the report")

    title_fail = "Still failing" if d["baseline"]["found"] else "Failing"
    section(title_fail, [f"- **{c['id']}** {c['topic']}: {fmt.first_failure(c)}" for c in still_failing])
    section("Needs review: applicability changed", [f"- {fmt.review_line(r)}" for r in d.get("needs_review", [])])

    lines.append("")
    tally = [f"{counts['GAP']} GAP"]
    if counts["NEEDS_HARDWARE"]:  # a zero here reads as noise next to its explanation
        tally.append(f"{counts['NEEDS_HARDWARE']} NEEDS_HARDWARE (needs hardware witness test)")
    if d.get("warnings"):
        tally.append(f"{fmt.plural(len(d['warnings']), 'warning')} in the report")
    lines.append(" · ".join(tally) + "  ")
    link = f"[Full evidence report]({report_url})" if report_url else "Full evidence report: the `foretell-report` artifact of this run"
    lines.append(f"📄 {link} (HTML, CSV for Excel, JSON)  ")
    lines.append(f"_{DISCLAIMER}_")
    return lines


def render_error_comment(reason: str, hint: str | None, details: list[str] | None = None,
                         run_url: str | None = None) -> str:
    """Sticky comment for exit code 2. It replaces the previous run's results so they can't be
    mistaken for results of this commit."""
    lines = [COMMENT_MARKER, f"### ⚠️ Foretell could not evaluate — {reason}"]
    for item in (details or [])[:10]:
        lines.append(f"- {item}")
    if details and len(details) > 10:
        lines.append(f"- …and {len(details) - 10} more")
    if hint:
        lines.append("")
        lines.append(f"Check: {hint}")
    if run_url:
        lines.append(f"[Workflow run and logs]({run_url})")
    lines.append("")
    lines.append(f"_{DISCLAIMER}_")
    return "\n".join(lines) + "\n"


def write_error_outputs(out_dir: str | Path, reason: str, hint: str | None,
                        details: list[str] | None = None) -> Path:
    """On exit code 2: remove any previous report files and write only the error comment."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    for name in ("report.json", "report.csv", "report.html"):
        (out / name).unlink(missing_ok=True)
    path = out / "comment.md"
    path.write_text(render_error_comment(reason, hint, details), encoding="utf-8")
    return path


def render_terminal(d: dict, paths: dict[str, Path] | None = None, quiet: bool = False) -> str:
    verdict = f"foretell: {headline(d)} — {exit_reason(d)}"
    if quiet:
        return verdict + "\n"
    c = d["summary"]
    out = [
        f"Foretell {d['foretell_version']} · {d['robot']['model']} · {d['standard']['name']}",
        DISCLAIMER,
        f"commit {fmt.short_sha(d['run'].get('commit'))}"
        + (f" ({d['run']['branch']})" if d["run"].get("branch") else "")
        + f" · {baseline_phrase(d).replace('`', '')}",
        "",
        " · ".join(f"{s} {c[s]}" for s in ("FAIL", "GAP", "NEEDS_HARDWARE", "DOC", "PASS", "EXCEPTION", "N/A")),
    ]
    groups = regression_groups(d)
    if groups:
        out += ["", f"Regressed since main ({fmt.plural(d['regressed_count'], 'clause')}):"]
        for g in groups:
            out.append(f"  {g.head(bold=False)}")
            out.extend(f"    {e}" for e in g.evidence_lines)
            if g.more_evidence:
                out.append(f"    …and {g.more_evidence} more evidence changes")
            out.extend(f"    {f}" for f in g.fixes)
    regressed_parents = {ch["parent"] for ch in d["changes"] if ch["regression"]}
    still = [r for r in d["clauses"] if not r["is_subclause"] and r["status"] == "FAIL" and r["id"] not in regressed_parents]
    if still:
        out += ["", "Still failing:" if d["baseline"]["found"] else "Failing:"]
        out.extend(f"  {r['id']} {r['topic']}: {fmt.first_failure(r)}" for r in still)
    if d.get("needs_review"):
        out += ["", "Needs review: applicability changed:"]
        out.extend(f"  {fmt.review_line(r)}" for r in d["needs_review"])
    if d.get("warnings"):
        out += ["", "Warnings:"]
        out.extend(f"  {w}" for w in d["warnings"])
    if paths:
        others = ", ".join(p.name for k, p in paths.items() if k != "html")
        out += ["", f"Report: {paths['html']} (also {others})"]
    out += ["", verdict]
    return "\n".join(out) + "\n"


def render_comment(d: dict, report_url: str | None = None, context: str = "pr") -> str:
    calm = d["regressed_count"] == 0
    cap = 10
    lines = _comment_lines(d, report_url, cap, context)
    # Keep the calm comment short: shrink the lists until it fits (spec §4.4).
    while calm and len(lines) > COMMENT_MAX_LINES_CALM and cap > 1:
        cap -= 1
        lines = _comment_lines(d, report_url, cap, context)
    return "\n".join(lines) + "\n"
