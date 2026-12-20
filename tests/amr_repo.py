"""Builds a temporary AMR repo like the demo, for engine tests."""

from __future__ import annotations

import textwrap
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import quoteattr

from foretell.config import load_config
from foretell.engine import evaluate

FOREST = textwrap.dedent("""\
    standard: iso3691_4_2023
    robot:
      model: "PalletRunner 600"
      type: pallet_mover
      mass_kg: 280
      max_payload_kg: 600
      documented_max_speed_mps: {{automatic: {doc_max}, manual: 0.5}}
      source: "Technical file TF-02 §3.1"
      safety_scanners: ["front: safety laser scanner, PLd", "rear: safety laser scanner, PLd"]
    results: ["build/test_results/**/*.xml"]
    block_on: [{block_on}]
    clauses:
      "4.2":
        evidence:
          - config_check: speed_field_bands
            file: config/safety_fields.yaml
            speed_limit: robot.documented_max_speed_mps.automatic
      "4.3":
        evidence:
          - config_check: max_param
            file: config/nav2_params.yaml
            key: controller_server.ros__parameters.FollowPath.max_vel_x
            max: robot.documented_max_speed_mps.automatic
      "4.8":
        evidence:
          - test: "test_fields::*"
            trust: sim_only
          - config_check: speed_field_bands
            file: config/safety_fields.yaml
            speed_limit: robot.documented_max_speed_mps.automatic
      "4.7":
        evidence:
          - document: docs/stability_test_report.md
            section: "2 Tilt table results"
      "4.10": {{applies: false, reason: "No towing function"}}
      "4.12":
        evidence:
          - document: docs/emc_report.md
            section: "Immunity summary"
      "6":
        evidence:
          - document: docs/technical_file.md
            section: "3.1 Speeds"
      "A": {{applies: true, exception: "Operating zones prepared by site integrator per handover doc HD-01"}}
    """)

FIELDS = """response_time_s: 0.12
brake_engage_s: 0.08
decel_at_max_payload_mps2: 0.70
tolerance_m: 0.05
bands:
  - {v_max: 0.3, stop_field_m: 0.35}
  - {v_max: 0.8, stop_field_m: 0.80}
  - {v_max: 1.2, stop_field_m: 1.35}
"""

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
GIT = {"commit": "abc123", "branch": "feature/speed"}


def braking_distance(v, t_react=0.2, a=0.70):
    return v * t_react + v * v / (2 * a)


def junit(cases) -> str:
    """cases: (classname, name, outcome, [property values], message)."""
    out = ['<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="pytest">']
    for classname, name, outcome, props, msg in cases:
        out.append(f"<testcase classname={quoteattr(classname)} name={quoteattr(name)} time=\"0.01\">")
        if props:
            out.append("<properties>" + "".join(
                f'<property name="foretell_clause" value={quoteattr(p)}/>' for p in props) + "</properties>")
        if outcome == "failed":
            out.append(f"<failure message={quoteattr(msg)}>trace</failure>")
        elif outcome == "skipped":
            out.append(f"<skipped message={quoteattr(msg)}/>")
        out.append("</testcase>")
    out.append("</testsuite></testsuites>")
    return "".join(out)


def team_cases(max_vel_x):
    d = braking_distance(max_vel_x)
    braking = ("passed", "") if d <= 1.35 else ("failed", f"AssertionError: stopping distance {d:.3f} m exceeds field 1.35 m")
    return [
        ("tests.test_braking", "test_stop_inside_field", braking[0], ["4.2", "4.8"], braking[1]),
        ("tests.test_fields", "test_front_field_width", "passed", [], ""),
        ("tests.test_modes", "test_manual_speed_limit", "passed", ["4.9;trust=config"], ""),
    ]


def make_repo(root: Path, *, max_vel_x=1.0, doc_max=1.2, block_on="fail", cases=None, write_results=True) -> Path:
    (root / "config").mkdir(parents=True, exist_ok=True)
    (root / "docs").mkdir(exist_ok=True)
    (root / "foretell.yaml").write_text(FOREST.format(doc_max=doc_max, block_on=block_on), encoding="utf-8")
    (root / "config/nav2_params.yaml").write_text(
        f"controller_server:\n  ros__parameters:\n    FollowPath:\n      max_vel_x: {max_vel_x}\n", encoding="utf-8")
    (root / "config/safety_fields.yaml").write_text(FIELDS, encoding="utf-8")
    (root / "docs/technical_file.md").write_text("# TF-02\n## 3.1 Speeds\n", encoding="utf-8")
    (root / "docs/stability_test_report.md").write_text("# Stability test report\n", encoding="utf-8")
    (root / "docs/emc_report.md").write_text("# EMC report\n", encoding="utf-8")
    if write_results:
        res = root / "build/test_results"
        res.mkdir(parents=True, exist_ok=True)
        (res / "pytest.xml").write_text(junit(cases if cases is not None else team_cases(max_vel_x)), encoding="utf-8")
    return root


def run(root: Path, baseline=None):
    cfg = load_config(root / "foretell.yaml")
    return evaluate(cfg, root, baseline=baseline, git=GIT, now=NOW)
