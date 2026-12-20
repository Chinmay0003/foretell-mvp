"""Display formatting shared by the HTML report, CSV and PR comment. Units everywhere, no nested brackets."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

# Runner boilerplate at the start of a failure line (comment only; the report keeps the full text).
_RUNNER_PREFIX = re.compile(r"^(?:E\s+)?(?:AssertionError:\s*|assert\s+|Failure:\s*|Failed:\s*|FAILED:?\s+)", re.I)

TRUST_LEGEND = (
    ("analytic", "calculated from declared values, not measured"),
    ("sim_only", "passed in simulation or software tests, not witnessed on hardware"),
    ("config", "checked directly against the configuration that ships"),
    ("hardware_witnessed", "physical test on the robot, witnessed and recorded"),
    ("document", "document listed as evidence, not verified by Foretell"),
)

ROUTE_ORDER = ("hardware", "document", "sim", "config")

ROBOT_TYPE_LABELS = {
    "pallet_mover": "pallet mover",
    "tugger": "tugger",
    "cart_mover": "cart mover",
    "forklift_amr": "forklift AMR",
    "other": "other",
}


def num(x: float | int | None) -> str:
    """Plain number without float noise: 1.0 -> '1', 1.3186 -> '1.3186'."""
    if x is None:
        return "—"
    return f"{round(float(x), 4):g}"


def unit(x: float | int | None, u: str | None) -> str:
    if x is None:
        return "—"
    return f"{num(x)} {u}" if u else num(x)


def metres(x: float | None, places: int = 3) -> str:
    return "—" if x is None else f"{x:.{places}f} m"


def seconds(x: float | None) -> str:
    if x is None:
        return "—"
    return f"{x:.3f} s" if x < 10 else f"{x:.1f} s"


def date_display(iso: str | None) -> str:
    """'2026-12-20T12:00:00+00:00' -> '2026-12-20 12:00 UTC'."""
    if not iso:
        return "—"
    try:
        dt = datetime.fromisoformat(iso)
    except ValueError:
        return iso
    off = dt.utcoffset()
    tz = "UTC" if off is not None and off.total_seconds() == 0 else (dt.strftime("%z") or "")
    return f"{dt:%Y-%m-%d %H:%M} {tz}".strip()


def short_sha(sha: str | None) -> str:
    return sha[:7] if sha else "—"


def short_test_name(test_id: str) -> str:
    """'tests.test_braking::test_stop' -> 'test_braking::test_stop' (comment only; the report keeps the full id)."""
    classname, sep, name = test_id.partition("::")
    if not sep:
        return test_id
    return f"{classname.rsplit('.', 1)[-1]}::{name}"


def clean_failure_line(msg: str) -> str:
    """'AssertionError: stopping distance 1.467 m ...' -> 'stopping distance 1.467 m ...'."""
    cleaned = msg.strip()
    while True:
        new = _RUNNER_PREFIX.sub("", cleaned, count=1).strip()
        if new == cleaned:
            break
        cleaned = new
    return cleaned or msg.strip()


def short_topic(topic: str) -> str:
    """'Protective devices incl. personnel detection' -> 'Protective devices' (comment only)."""
    return re.split(r" incl\. | \(", topic, maxsplit=1)[0]


def evidence_name(ev: dict[str, Any], short: bool = False) -> str:
    if ev.get("kind") == "test" and short and ev.get("outcome") != "no_match":
        return short_test_name(ev["name"])
    return ev.get("name", ev.get("key", ""))


def evidence_change_line(ch: dict[str, Any], short: bool = True) -> str:
    """'speed_field_bands: pass → fail — no protective field covers 1.2–1.3 m/s'."""
    name = ch["name"]
    if short and ch["key"].startswith("test:"):
        name = short_test_name(name)
    before = ch["before"] or "new"
    after = ch["after"] or "removed"
    msg = (ch.get("message") or "").strip()
    if short and ch["key"].startswith("test:"):
        msg = clean_failure_line(msg)
    return f"{name}: {before} → {after}" + (f" — {msg}" if msg else "")


def status_change(before: str | None, after: str | None) -> str:
    return f"{before or 'new'} → {after or 'removed'}"


def review_line(item: dict[str, Any]) -> str:
    """'4.12 PASS → N/A (reason: "EMC handled by supplier") — needs safety review'."""
    reason = item.get("after_reason")
    why = item["why"]
    if why == "reason changed":
        detail = f'reason changed from "{item.get("before_reason") or ""}" to "{reason or ""}"'
        return f"{item['clause']} {item['after']}: {detail} — needs safety review"
    r = f' (reason: "{reason}")' if reason else ""
    return f"{item['clause']} {status_change(item['before'], item['after'])}{r} — needs safety review"


def first_failure(row: dict[str, Any]) -> str:
    for ev in row.get("evidence", []):
        if ev.get("outcome") == "fail":
            msg = ev.get("message") or "failed"
            if ev.get("kind") == "test":
                msg = clean_failure_line(msg)
            return f"{evidence_name(ev, short=True)} — {msg}"
    return ""


def plural(n: int, word: str) -> str:
    return f"{n} {word}{'' if n == 1 else 's'}"
