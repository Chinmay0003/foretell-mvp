"""Evidence report outputs: report.json, report.csv, report.html, comment.md (spec §4).

Everything renders from the report dict (Report.to_dict()), so a report.json can be re-rendered later.
"""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

from jinja2 import Environment, PackageLoader, select_autoescape

from . import DISCLAIMER
from . import format as fmt
from .engine import Report

COMMENT_MARKER = "<!-- foretell -->"
COMMENT_MAX_LINES_CALM = 15  # when nothing regressed (spec §4.4)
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
                    date=fmt.date_display, sha=fmt.short_sha)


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
        "change_line": lambda ch: fmt.evidence_change_line(ch, short=False),
        "review_line": fmt.review_line,
        "status_change": fmt.status_change,
    }


def render_html(d: dict, file_url_base: str | None = None) -> str:
    return _env.get_template("report.html.j2").render(**html_view(d, file_url_base))


# ---------------------------------------------------------------- comment.md


def _comment_lines(d: dict, report_url: str | None, cap: int) -> list[str]:
    counts = d["summary"]
    rows = {c["id"]: c for c in d["clauses"]}
    blocked = d["exit_code"] == 1
    regressions = [ch for ch in d["changes"] if ch["regression"]]
    regressed_parents = {ch["parent"] for ch in regressions}
    n_reg = d["regressed_count"]
    failing = [c for c in d["clauses"] if not c["is_subclause"] and c["status"] == "FAIL"]
    still_failing = [c for c in failing if c["id"] not in regressed_parents]

    if n_reg:
        headline = f"{'❌' if blocked else '⚠️'} {fmt.plural(n_reg, 'clause')} regressed"
    elif failing:
        headline = f"❌ {fmt.plural(len(failing), 'clause')} failing"
    else:
        headline = "✅ No failing clauses"
    if blocked:
        headline += " · merge blocked"

    robot = d["robot"]
    meta = f"{robot['model']} · {d['standard']['name']} · commit `{fmt.short_sha(d['run'].get('commit'))}`"
    if d["baseline"]["found"]:
        base_sha = d["baseline"].get("commit")
        meta += f" vs main `{fmt.short_sha(base_sha)}`" if base_sha else " vs main"
    else:
        meta += " · no baseline from main yet, so changes are not shown"

    lines = [COMMENT_MARKER, f"### {headline}", meta]

    def section(title: str, items: list[str]) -> None:
        if not items:
            return
        lines.append("")
        lines.append(f"**{title}**")
        shown = items[:cap]
        lines.extend(shown)
        if len(items) > cap:
            lines.append(f"- …and {len(items) - cap} more in the report")

    reg_items: list[str] = []
    for ch in regressions:
        topic = rows.get(ch["clause"], {}).get("topic", "")
        reg_items.append(f"- **{ch['clause']}** {topic}: {fmt.status_change(ch['before'], ch['after'])}")
        evs = ch["evidence_changes"]
        for ec in evs[:5]:
            reg_items.append(f"  - {fmt.evidence_change_line(ec)}")
        if len(evs) > 5:
            reg_items.append(f"  - …and {len(evs) - 5} more evidence changes")
    # Cap regressions by clause, not by line.
    if regressions:
        lines.append("")
        lines.append("**Regressed since main**")
        kept, clauses_shown = [], 0
        for item in reg_items:
            if item.startswith("- "):
                clauses_shown += 1
                if clauses_shown > 10:
                    break
            kept.append(item)
        lines.extend(kept)
        if len(regressions) > 10:
            lines.append(f"- …and {len(regressions) - 10} more in the report")

    title_fail = "Still failing" if d["baseline"]["found"] else "Failing"
    section(title_fail, [f"- **{c['id']}** {c['topic']}: {fmt.first_failure(c)}" for c in still_failing])
    section("Needs review: applicability changed", [f"- {fmt.review_line(r)}" for r in d.get("needs_review", [])])

    lines.append("")
    lines.append(f"{counts['GAP']} GAP · {counts['NEEDS_HARDWARE']} NEEDS_HARDWARE (needs hardware witness test)"
                 + (f" · {fmt.plural(len(d['warnings']), 'warning')} in the report" if d.get("warnings") else "")
                 + "  ")
    link = f"[Full evidence report]({report_url})" if report_url else "Full evidence report: the `foretell-report` artifact of this run"
    lines.append(f"📄 {link} (HTML, CSV for Excel, JSON)  ")
    lines.append(f"_{DISCLAIMER}_")
    return lines


def render_comment(d: dict, report_url: str | None = None) -> str:
    calm = d["regressed_count"] == 0
    cap = 10
    lines = _comment_lines(d, report_url, cap)
    # Keep the calm comment short: shrink the lists until it fits (spec §4.4).
    while calm and len(lines) > COMMENT_MAX_LINES_CALM and cap > 1:
        cap -= 1
        lines = _comment_lines(d, report_url, cap)
    return "\n".join(lines) + "\n"
