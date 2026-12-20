"""`foretell init`: a starter foretell.yaml built from the catalogue. It passes validation as written."""

from __future__ import annotations

import json

from . import DISCLAIMER
from .catalogue import Catalogue


def starter_config(catalogue: Catalogue, model: str = "CHANGE ME: robot model", robot_type: str = "other") -> str:
    clause_lines = "\n".join(
        f'  # "{c.id}"{" " * (6 - len(c.id))}{c.route:<9} {c.topic}' for c in catalogue.clauses.values())
    return f"""\
# foretell.yaml: Foretell project config, one per robot model.
# {DISCLAIMER}
# `foretell catalogue` lists clause ids, routes and topics. `foretell evaluate` checks this file.

standard: {catalogue.name}

# 1. Describe the robot the way its spec sheet does. All of it appears in the report header.
robot:
  model: {json.dumps(model, ensure_ascii=False)}
  type: {robot_type}               # pallet_mover | tugger | cart_mover | forklift_amr | other
  # mass_kg: 280
  # max_payload_kg: 600
  # documented_max_speed_mps: {{automatic: 1.2, manual: 0.5}}   # from the technical file
  # source: "Technical file TF-02 §3.1"
  # safety_scanners: ["front: safety laser scanner, PLd", "rear: safety laser scanner, PLd"]

# 2. Where your test runners write JUnit XML (pytest, gtest, launch_testing, colcon).
results: ["build/test_results/**/*.xml"]

block_on: [fail]                # fail | gap
# csv_delimiter: ";"            # if your certifier's Excel is set to German or French

# 3. Link evidence to clauses. A clause that is not listed shows as GAP.
clauses:
  # Quickest win: check the configured max speed against the documented max.
  # "4.3":
  #   evidence:
  #     - config_check: max_param
  #       file: config/nav2_params.yaml          # any YAML or JSON file
  #       key: controller_server.ros__parameters.FollowPath.max_vel_x
  #       max: robot.documented_max_speed_mps.automatic
  #
  # Other kinds of evidence:
  #     - test: "test_braking::test_stop_inside_field*"   # glob on JUnit classname::name
  #       trust: sim_only                                  # analytic | sim_only | config | hardware_witnessed
  #     - config_check: speed_field_bands                  # protective field sets vs stopping distance
  #       file: config/safety_fields.yaml
  #       speed_limit: robot.documented_max_speed_mps.automatic
  #     - document: docs/technical_file.md
  #       section: "3.1 Speeds"
  #
  # Not relevant to this robot:   "4.10": {{applies: false, reason: "No towing function"}}
  # Declared exception:           "A": {{applies: true, exception: "Operating zones prepared by the site integrator"}}
  # Sub-clauses work too:         "4.9.4": {{applies: true, exception: "..."}}
  # Pytest tests can also be linked in code: @pytest.mark.clause("4.8")
  #
  # Clauses in {catalogue.standard} (id, route, topic):
{clause_lines}
"""


def next_steps(path: str, catalogue: Catalogue) -> str:
    return f"""\
Wrote {path}: {len(catalogue.clauses)} clauses from {catalogue.standard}, all GAP until you add evidence.

Fill in these three things first:
  1. robot: model, type, payload, documented max speed per mode and its source.
  2. results: the glob where your tests write JUnit XML.
  3. One clause with evidence. Quickest win: 4.3 Speed control with max_param, which
     checks your configured max speed against the documented max (example in the file).

Then run: foretell evaluate
{DISCLAIMER}
"""
