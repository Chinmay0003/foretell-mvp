import copy
import textwrap

import pytest
import yaml

from foretell.config import (
    ConfigError,
    DocumentEvidence,
    MaxParamCheck,
    SpeedFieldBandsCheck,
    TestEvidence,
    load_config,
    parse_config,
)

SPEC_EXAMPLE = textwrap.dedent(
    """\
    standard: iso3691_4_2023
    robot:
      model: "PalletRunner 600"
      type: pallet_mover
      mass_kg: 280
      max_payload_kg: 600
      documented_max_speed_mps: {automatic: 1.2, manual: 0.5}
      source: "Technical file TF-02 §3.1"
      safety_scanners: ["front: safety laser scanner, PLd", "rear: safety laser scanner, PLd"]
    results: ["build/test_results/**/*.xml"]
    block_on: [fail]
    clauses:
      "4.2":
        applies: true
        evidence:
          - test: "test_braking::test_stop_inside_field*"
            trust: sim_only
          - config_check: speed_field_bands
            file: config/safety_fields.yaml
            speed_limit: robot.documented_max_speed_mps.automatic
      "4.3":
        applies: true
        evidence:
          - config_check: max_param
            file: config/nav2_params.yaml
            key: controller_server.ros__parameters.FollowPath.max_vel_x
            max: robot.documented_max_speed_mps.automatic
      "4.8":
        applies: true
        evidence:
          - test: "test_fields::*"
      "4.9.4": {applies: true, exception: "Handled by site risk assessment per HD-01"}
      "4.10": {applies: false, reason: "No towing function"}
      "6":
        applies: true
        evidence:
          - document: docs/technical_file.md
            section: "3.1 Speeds"
      "A": {applies: true, exception: "Operating zones prepared by site integrator per handover doc HD-01"}
    """
)


@pytest.fixture
def data():
    return yaml.safe_load(SPEC_EXAMPLE)


def errors_for(data):
    with pytest.raises(ConfigError) as exc:
        parse_config(data)
    return exc.value.errors


def one_error(data, *fragments):
    errs = errors_for(data)
    assert len(errs) == 1, errs
    for f in fragments:
        assert f in errs[0], errs[0]
    return errs[0]


# ------------------------------------------------------------ valid config


def test_spec_example_loads(tmp_path):
    p = tmp_path / "foretell.yaml"
    p.write_text(SPEC_EXAMPLE, encoding="utf-8")
    cfg = load_config(p)

    assert cfg.standard == "iso3691_4_2023"
    assert cfg.robot.model == "PalletRunner 600"
    assert cfg.robot.type == "pallet_mover"
    assert cfg.robot.documented_max_speed_mps == {"automatic": 1.2, "manual": 0.5}
    assert cfg.robot.safety_scanners[0].startswith("front")
    assert cfg.results == ("build/test_results/**/*.xml",)
    assert cfg.block_on == ("fail",)

    c42 = cfg.clauses["4.2"]
    assert c42.evidence[0] == TestEvidence("test_braking::test_stop_inside_field*", "sim_only")
    bands = c42.evidence[1]
    assert isinstance(bands, SpeedFieldBandsCheck)
    assert bands.speed_limit == 1.2 and bands.trust == "analytic"
    assert bands.speed_limit_ref == "robot.documented_max_speed_mps.automatic"

    mp = cfg.clauses["4.3"].evidence[0]
    assert isinstance(mp, MaxParamCheck)
    assert mp.max == 1.2 and mp.trust == "config"
    assert mp.source == "Technical file TF-02 §3.1"  # defaulted from robot.source

    assert cfg.clauses["4.8"].evidence[0].trust == "sim_only"  # default trust
    assert cfg.clauses["4.10"].applies is False and cfg.clauses["4.10"].reason == "No towing function"
    assert cfg.clauses["6"].evidence[0] == DocumentEvidence("docs/technical_file.md", "3.1 Speeds")

    sub = cfg.clauses["4.9.4"]
    assert sub.catalogue_id == "4.9" and sub.is_subclause
    assert cfg.exceptions == ["4.9.4", "A"]


def test_minimal_config(data):
    cfg = parse_config({"standard": "iso3691_4_2023", "robot": {"model": "X", "type": "tugger"},
                        "results": ["*.xml"]})
    assert cfg.clauses == {} and cfg.block_on == ("fail",)


def test_numeric_max_and_explicit_source(data):
    data["clauses"]["4.3"]["evidence"][0].update(max=1.5, source="TF-09")
    ev = parse_config(data).clauses["4.3"].evidence[0]
    assert ev.max == 1.5 and ev.max_ref is None and ev.source == "TF-09"


def test_analytic_trust_accepted(data):
    data["clauses"]["4.8"]["evidence"][0]["trust"] = "analytic"
    assert parse_config(data).clauses["4.8"].evidence[0].trust == "analytic"


# ------------------------------------------------------------ top level


def test_file_not_found(tmp_path):
    with pytest.raises(ConfigError, match="foretell init"):
        load_config(tmp_path / "foretell.yaml")


def test_invalid_yaml(tmp_path):
    p = tmp_path / "foretell.yaml"
    p.write_text("robot: [unclosed", encoding="utf-8")
    with pytest.raises(ConfigError, match="not valid YAML"):
        load_config(p)


def test_duplicate_keys_rejected(tmp_path):
    p = tmp_path / "foretell.yaml"
    p.write_text(SPEC_EXAMPLE + '  "4.2": {applies: false, reason: x}\n', encoding="utf-8")
    with pytest.raises(ConfigError, match="duplicate key '4.2'"):
        load_config(p)


def test_top_level_not_mapping():
    one_error(["a"], "top level must be a mapping")


def test_missing_required_keys(data):
    del data["robot"], data["results"]
    errs = errors_for(data)
    assert any("missing required key 'robot'" in e for e in errs)
    assert any("missing required key 'results'" in e for e in errs)


def test_unknown_top_level_key_with_suggestion(data):
    data["clause"] = {}
    one_error(data, "unknown key 'clause'", "did you mean 'clauses'")


def test_unknown_standard(data):
    data["standard"] = "iso13482"
    one_error(data, "standard:", "unknown standard 'iso13482'")


def test_results_must_be_list(data):
    data["results"] = "build/*.xml"
    one_error(data, "results:", "non-empty list")


def test_block_on_values(data):
    data["block_on"] = ["fail", "needs_hardware"]
    one_error(data, "block_on[1]", "fail, gap")


def test_all_errors_reported_together(data):
    data["block_on"] = ["nope"]
    data["robot"]["type"] = "drone"
    data["clauses"]["4.8"]["evidence"][0]["trust"] = "trusted"
    assert len(errors_for(data)) == 3


# ------------------------------------------------------------ robot block


def test_robot_as_string_gets_migration_hint(data):
    data["robot"] = "AisleRunner AMR v2"
    errs = errors_for(data)
    assert any("must be a mapping describing the robot" in e for e in errs)


def test_robot_missing_model_and_type(data):
    data["robot"] = {"mass_kg": 280}
    errs = errors_for(data)
    assert any("robot: missing required key 'model'" in e for e in errs)
    assert any("robot: missing required key 'type'" in e for e in errs)


def test_robot_type_enum(data):
    data["robot"]["type"] = "picker"
    one_error(data, "robot.type", "pallet_mover, tugger, cart_mover, forklift_amr, other")


def test_robot_negative_speed(data):
    data["robot"]["documented_max_speed_mps"]["manual"] = -0.5
    one_error(data, "robot.documented_max_speed_mps.manual", "positive number")


def test_robot_payload_must_be_number(data):
    data["robot"]["max_payload_kg"] = "600 kg"
    one_error(data, "robot.max_payload_kg", 'got "600 kg"')


def test_robot_unknown_key(data):
    data["robot"]["max_speed"] = 1.2
    one_error(data, "robot: unknown key 'max_speed'")


# ------------------------------------------------------------ clause keys


def test_unquoted_float_clause_id():
    raw = yaml.safe_load(SPEC_EXAMPLE.replace('"4.10":', "4.10:"))
    one_error(raw, "4.1", "read as a number", "Quote every clause id")


def test_unknown_clause_with_suggestion(data):
    data["clauses"]["4.15"] = {"applies": True}
    one_error(data, 'clauses."4.15"', "no clause 4.15", "foretell catalogue")


def test_subclause_without_catalogue_parent(data):
    data["clauses"]["7.1"] = {"applies": True, "exception": "x"}
    one_error(data, 'clauses."7.1"', "no clause 7.1 (or parent clause)")


def test_malformed_clause_id(data):
    data["clauses"]["4.x"] = {"applies": True}
    one_error(data, 'clauses."4.x"', "not a valid clause id")


def test_subclause_accepted(data):
    data["clauses"]["4.8.2"] = {"evidence": [{"test": "test_fields::test_rear*"}]}
    c = parse_config(data).clauses["4.8.2"]
    assert c.catalogue_id == "4.8" and c.applies is True


# ------------------------------------------------------------ applies / exception


def test_applies_false_needs_reason(data):
    data["clauses"]["4.10"] = {"applies": False}
    one_error(data, 'clauses."4.10"', "needs a reason")


def test_applies_must_be_bool(data):
    data["clauses"]["4.10"]["applies"] = "no"
    one_error(data, "applies", "true or false")


def test_exception_and_applies_false_conflict(data):
    data["clauses"]["4.10"]["exception"] = "x"
    one_error(data, "either applies: false", "not both")


def test_reason_without_applies_false(data):
    data["clauses"]["A"]["reason"] = "x"
    one_error(data, 'clauses."A".reason', "use exception:")


def test_applies_false_with_evidence(data):
    data["clauses"]["4.10"]["evidence"] = [{"test": "t::*"}]
    one_error(data, "cannot list evidence")


def test_empty_exception_reason(data):
    data["clauses"]["A"]["exception"] = ""
    one_error(data, 'clauses."A".exception', "non-empty string")


# ------------------------------------------------------------ evidence items


def test_evidence_needs_exactly_one_kind(data):
    data["clauses"]["4.8"]["evidence"] = [{"test": "a::*", "document": "x.md"}]
    one_error(data, "evidence[0]", "exactly one of", "found test, document")


def test_evidence_with_no_kind(data):
    data["clauses"]["4.8"]["evidence"] = [{"trust": "sim_only"}]
    one_error(data, "evidence[0]", "found none")


def test_unknown_trust(data):
    data["clauses"]["4.8"]["evidence"][0]["trust"] = "witnessed"
    one_error(data, 'clauses."4.8".evidence[0].trust', "sim_only, analytic, hardware_witnessed, config")


def test_unknown_config_check(data):
    data["clauses"]["4.3"]["evidence"] = [{"config_check": "min_param", "file": "f", "key": "k", "max": 1}]
    one_error(data, "config_check", "unknown check", "max_param, speed_field_bands")


def test_max_param_missing_keys(data):
    data["clauses"]["4.3"]["evidence"] = [{"config_check": "max_param", "file": "f.yaml"}]
    errs = errors_for(data)
    assert any("missing required key 'key'" in e for e in errs)
    assert any("missing required key 'max'" in e for e in errs)


def test_max_param_max_not_a_number(data):
    data["clauses"]["4.3"]["evidence"][0]["max"] = "1.2 m/s"
    one_error(data, 'clauses."4.3".evidence[0].max', "number or a robot.* reference")


def test_max_param_bad_robot_reference(data):
    data["clauses"]["4.3"]["evidence"][0]["max"] = "robot.documented_max_speed_mps.auto"
    one_error(data, "evidence[0].max", "does not exist in the robot: block")


def test_robot_reference_to_non_number(data):
    data["clauses"]["4.3"]["evidence"][0]["max"] = "robot.model"
    one_error(data, "must be a number in the robot: block")


def test_speed_field_bands_requires_speed_limit(data):
    data["clauses"]["4.2"]["evidence"][1].pop("speed_limit")
    one_error(data, "evidence[1]", "missing required key 'speed_limit'")


def test_trust_not_allowed_on_config_check(data):
    data["clauses"]["4.3"]["evidence"][0]["trust"] = "hardware_witnessed"
    one_error(data, "unknown key 'trust'")


def test_error_message_format(tmp_path, data):
    bad = copy.deepcopy(data)
    bad["block_on"] = ["oops"]
    p = tmp_path / "foretell.yaml"
    p.write_text(yaml.safe_dump(bad, allow_unicode=True), encoding="utf-8")
    with pytest.raises(ConfigError) as exc:
        load_config(p)
    msg = str(exc.value)
    assert msg.startswith(f"{p}: 1 problem found")
    assert "\n  - block_on[0]: expected one of fail, gap, got \"oops\"" in msg


# ------------------------------------------------------------ units and csv_delimiter

from foretell.config import infer_unit  # noqa: E402


@pytest.mark.parametrize("ref,unit", [
    ("robot.documented_max_speed_mps.automatic", "m/s"),
    ("robot.max_payload_kg", "kg"),
    ("robot.mass_kg", "kg"),
    ("robot.wheelbase_m", "m"),
    ("robot.model", None),
    (None, None),
    ("1.2", None),
])
def test_infer_unit(ref, unit):
    assert infer_unit(ref) == unit


def test_max_param_unit_inferred_from_robot_reference(data):
    assert parse_config(data).clauses["4.3"].evidence[0].unit == "m/s"


def test_max_param_plain_number_has_no_unit(data):
    data["clauses"]["4.3"]["evidence"][0]["max"] = 1.2
    assert parse_config(data).clauses["4.3"].evidence[0].unit is None


def test_max_param_explicit_unit_wins(data):
    data["clauses"]["4.3"]["evidence"][0].update(max=0.5, unit="m/s²")
    assert parse_config(data).clauses["4.3"].evidence[0].unit == "m/s²"


def test_csv_delimiter(data):
    assert parse_config(data).csv_delimiter == ","
    data["csv_delimiter"] = ";"
    assert parse_config(data).csv_delimiter == ";"
    data["csv_delimiter"] = "|"
    one_error(data, "csv_delimiter", 'expected "," or ";"')
