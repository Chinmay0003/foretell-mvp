"""Built-in config checks: max_param and speed_field_bands.

Both read files from the customer's repo, relative to the directory holding foretell.yaml.
A check never raises for a problem in the customer's files: it returns a failing result
whose message says what is wrong.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from .config import MaxParamCheck, SpeedFieldBandsCheck

EPS = 1e-9


@dataclass(frozen=True)
class CheckResult:
    outcome: str  # pass | fail
    message: str
    details: dict[str, Any] = field(default_factory=dict)


def _num(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _g(x: float) -> str:
    return f"{x:g}"


def _load_data_file(root: Path, rel: str) -> tuple[Any, str | None]:
    """Load a YAML or JSON file. Returns (data, error message)."""
    path = root / rel
    if not path.is_file():
        return None, f"file not found: {rel}"
    try:
        text = path.read_text(encoding="utf-8")
        if path.suffix.lower() == ".json":
            return json.loads(text), None
        return yaml.safe_load(text), None
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, yaml.YAMLError) as e:
        first = str(e).splitlines()[0] if str(e) else type(e).__name__
        return None, f"cannot parse {rel}: {first}"


def lookup_dotted(data: Any, key: str) -> tuple[Any, str | None]:
    """Follow a dotted key path; numeric segments index lists. Returns (value, error message)."""
    node = data
    walked: list[str] = []
    for part in key.split("."):
        if isinstance(node, dict) and part in node:
            node = node[part]
        elif isinstance(node, list) and part.isdigit() and int(part) < len(node):
            node = node[int(part)]
        else:
            where = ".".join(walked) or "the top level"
            return None, f"key not found: {key} (no '{part}' under {where})"
        walked.append(part)
    return node, None


# ---------------------------------------------------------------- max_param


def with_unit(x: float, unit: str | None) -> str:
    return f"{_g(x)} {unit}" if unit else _g(x)


def run_max_param(check: MaxParamCheck, root: str | Path) -> CheckResult:
    root = Path(root)
    label = "documented max" if check.max_ref else "max"
    src = f" — source: {check.source}" if check.source else ""
    details: dict[str, Any] = {"file": check.file, "key": check.key, "value": None, "max": check.max,
                               "max_ref": check.max_ref, "unit": check.unit, "source": check.source}

    data, error = _load_data_file(root, check.file)
    if error is None:
        value, error = lookup_dotted(data, check.key)
    if error is None and not _num(value):
        error = f"{check.key} in {check.file} is not a number (got {value!r})"
    if error is not None:
        return CheckResult("fail", error, details)

    details["value"] = value
    v, m = with_unit(value, check.unit), with_unit(check.max, check.unit)
    if value <= check.max + EPS:
        return CheckResult("pass", f"configured {v} ≤ {label} {m}{src}", details)
    return CheckResult("fail", f"configured {v} > {label} {m}{src}", details)


# ---------------------------------------------------------------- speed_field_bands


@dataclass(frozen=True)
class BandResult:
    index: int  # 1-based, as listed in the file
    v_min: float
    v_max: float
    stop_field_m: float
    required_m: float
    margin_m: float
    ok: bool
    max_supported_speed_mps: float  # highest speed this band's protective field supports

    def to_dict(self) -> dict[str, Any]:
        return {"band": self.index, "v_min": self.v_min, "v_max": self.v_max,
                "stop_field_m": self.stop_field_m, "required_m": round(self.required_m, 4),
                "margin_m": round(self.margin_m, 4), "ok": self.ok,
                "max_supported_speed_mps": round(self.max_supported_speed_mps, 4)}


def required_stopping_distance(v: float, response_s: float, brake_s: float, decel: float, tolerance: float) -> float:
    """v·(response + brake engage) + v²/(2·decel) + tolerance."""
    return v * (response_s + brake_s) + v * v / (2 * decel) + tolerance


def max_speed_for_field(field_m: float, response_s: float, brake_s: float, decel: float, tolerance: float) -> float:
    """Highest v with required_stopping_distance(v) <= field_m: solves v²/(2a) + v·T + tol = field for v."""
    budget = field_m - tolerance
    if budget <= 0:
        return 0.0
    t = response_s + brake_s
    return decel * (-t + math.sqrt(t * t + 2 * budget / decel))


def round_up(x: float, step: float = 0.01) -> float:
    """Round a distance up to the next step: suggested fields are never too small."""
    return math.ceil(x / step - 1e-9) * step


def round_down(x: float, step: float = 0.01) -> float:
    """Round a speed down: suggested speeds are never too high."""
    return math.floor(x / step + 1e-9) * step


def coverage_gaps(intervals: list[tuple[float, float]], limit: float) -> list[tuple[float, float]]:
    """Speed ranges in [0, limit] not covered by any (v_min, v_max] interval. Overlaps are fine."""
    gaps: list[tuple[float, float]] = []
    covered = 0.0
    for lo, hi in sorted(intervals):
        if covered >= limit - EPS:
            break
        if lo > covered + EPS:
            gaps.append((covered, min(lo, limit)))
        covered = max(covered, hi)
    if covered < limit - EPS:
        gaps.append((covered, limit))
    return gaps


def _validate_field_file(data: Any, rel: str) -> tuple[dict | None, list[str]]:
    problems: list[str] = []
    if not isinstance(data, dict):
        return None, [f"{rel} must be a mapping with response_time_s, brake_engage_s, "
                      "decel_at_max_payload_mps2, tolerance_m and bands"]
    params: dict[str, float] = {}
    for key, positive in (("response_time_s", False), ("brake_engage_s", False),
                          ("decel_at_max_payload_mps2", True), ("tolerance_m", False)):
        v = data.get(key)
        if not _num(v) or v < 0 or (positive and v <= 0):
            need = "a positive number" if positive else "a number ≥ 0"
            problems.append(f"{key} must be {need}, got {v!r}")
        else:
            params[key] = float(v)

    bands = data.get("bands")
    parsed: list[tuple[int, float, float, float]] = []
    if not isinstance(bands, list) or not bands:
        problems.append("bands must be a non-empty list of {v_max, stop_field_m}")
    else:
        prev_vmax = 0.0
        for i, b in enumerate(bands, start=1):
            if not isinstance(b, dict):
                problems.append(f"band {i} must be a mapping")
                continue
            v_max, field_m, v_min = b.get("v_max"), b.get("stop_field_m"), b.get("v_min")
            ok = True
            if not _num(v_max) or v_max <= 0:
                problems.append(f"band {i}: v_max must be a positive number, got {v_max!r}")
                ok = False
            if not _num(field_m) or field_m <= 0:
                problems.append(f"band {i}: stop_field_m must be a positive number, got {field_m!r}")
                ok = False
            if v_min is not None and (not _num(v_min) or v_min < 0):
                problems.append(f"band {i}: v_min must be a number ≥ 0, got {v_min!r}")
                ok = False
            if not ok:
                continue
            lo = float(v_min) if v_min is not None else prev_vmax
            if lo >= v_max:
                if v_min is None:
                    problems.append(f"band {i}: v_max {_g(v_max)} is not above the previous band's v_max "
                                    f"{_g(prev_vmax)}; list bands by increasing speed or give v_min")
                else:
                    problems.append(f"band {i}: v_min {_g(lo)} must be below v_max {_g(v_max)}")
                continue
            parsed.append((i, lo, float(v_max), float(field_m)))
            prev_vmax = float(v_max)
    if problems:
        return None, problems
    params["bands"] = parsed  # type: ignore[assignment]
    return params, []


def run_speed_field_bands(check: SpeedFieldBandsCheck, root: str | Path) -> CheckResult:
    """Check that protective field sets cover every speed and are big enough at each band's top speed.

    Coverage is checked up to the robot's *documented* max speed (check.speed_limit, normally
    robot.documented_max_speed_mps.automatic), not the speed configured in the navigation stack.
    The field sets are designed for the speeds the technical file promises. If the navigation
    config goes past the documented max, that is a separate fault, caught by the max_param check
    on 4.3. Keeping the two apart gives each failure a single cause: "config drifted past the
    documentation" fails 4.3 only, and "documented speed raised without a new field set" fails here.
    """
    root = Path(root)
    details: dict[str, Any] = {"file": check.file, "speed_limit": check.speed_limit,
                               "speed_limit_ref": check.speed_limit_ref, "source": check.source,
                               "gaps": [], "bands": [], "fixes": []}
    data, error = _load_data_file(root, check.file)
    if error is not None:
        return CheckResult("fail", error, details)
    params, problems = _validate_field_file(data, check.file)
    if params is None:
        return CheckResult("fail", f"invalid field-set file {check.file}: " + "; ".join(problems), details)

    for k in ("response_time_s", "brake_engage_s", "decel_at_max_payload_mps2", "tolerance_m"):
        details[k] = params[k]

    phys = (params["response_time_s"], params["brake_engage_s"], params["decel_at_max_payload_mps2"],
            params["tolerance_m"])
    band_results: list[BandResult] = []
    for idx, lo, hi, field_m in params["bands"]:
        req = required_stopping_distance(hi, *phys)
        margin = field_m - req
        band_results.append(BandResult(idx, lo, hi, field_m, req, margin, margin >= -EPS,
                                       max_speed_for_field(field_m, *phys)))
    details["bands"] = [b.to_dict() for b in band_results]

    gaps = coverage_gaps([(b.v_min, b.v_max) for b in band_results], check.speed_limit)
    covered_top = max(b.v_max for b in band_results)
    details["gaps"] = []
    failures: list[str] = []
    fixes: list[str] = []
    for a, b in gaps:
        a, b = round(a, 4), round(b, 4)
        # The field needed for a new field set covering this range is set by its top speed.
        need = required_stopping_distance(b, *phys)
        details["gaps"].append({"from": a, "to": b, "min_stop_field_m": round(need, 4)})
        failures.append(f"no protective field covers {_g(a)}–{_g(b)} m/s")
        fix = f"Fix: add a field set for {_g(a)}–{_g(b)} m/s with stop field ≥ {round_up(need):.2f} m"
        if a >= covered_top - EPS:  # gap at the top: lowering the max speed also closes it
            fix += f", or keep max speed ≤ {_g(a)} m/s"
        fixes.append(fix)
    for b in band_results:
        if not b.ok:
            failures.append(
                f"band {b.index} ({_g(b.v_min)}–{_g(b.v_max)} m/s): required stopping distance "
                f"{b.required_m:.3f} m exceeds protective field {b.stop_field_m:g} m "
                f"— margin {b.margin_m:.3f} m")
            fixes.append(
                f"Fix: band {b.index}'s {b.stop_field_m:g} m field supports up to "
                f"{round_down(b.max_supported_speed_mps):.2f} m/s; lower its v_max to ≤ "
                f"{round_down(b.max_supported_speed_mps):.2f} m/s or enlarge the stop field to ≥ "
                f"{round_up(b.required_m):.2f} m")
    details["fixes"] = fixes
    if failures:
        return CheckResult("fail", "; ".join(failures), details)

    worst = min(band_results, key=lambda b: b.margin_m)
    return CheckResult(
        "pass",
        f"speed bands cover 0–{_g(check.speed_limit)} m/s; smallest margin {worst.margin_m:.3f} m "
        f"in band {worst.index} at {_g(worst.v_max)} m/s. Analytic: confirm with a physical stopping test",
        details)
