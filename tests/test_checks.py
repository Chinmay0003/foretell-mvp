import json

import pytest

from foretell.checks import coverage_gaps, lookup_dotted, required_stopping_distance, run_max_param, run_speed_field_bands
from foretell.config import MaxParamCheck, SpeedFieldBandsCheck

NAV2 = """controller_server:
  ros__parameters:
    FollowPath:
      max_vel_x: {v}
"""

FIELDS = """response_time_s: 0.12
brake_engage_s: 0.08
decel_at_max_payload_mps2: 0.70
tolerance_m: 0.05
bands:
  - {v_max: 0.3, stop_field_m: 0.35}
  - {v_max: 0.8, stop_field_m: 0.80}
  - {v_max: 1.2, stop_field_m: 1.35}
"""

KEY = "controller_server.ros__parameters.FollowPath.max_vel_x"
REF = "robot.documented_max_speed_mps.automatic"
TF = "Technical file TF-02 §3.1"


def mp(max_=1.2, file="config/nav2_params.yaml", key=KEY):
    return MaxParamCheck(file=file, key=key, max=max_, max_ref=REF, source=TF, unit="m/s")


def sfb(limit=1.2):
    return SpeedFieldBandsCheck(file="config/safety_fields.yaml", speed_limit=limit, speed_limit_ref=REF, source=TF)


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "config").mkdir()

    def write(name, text):
        (tmp_path / name).write_text(text, encoding="utf-8")
        return tmp_path
    write.root = tmp_path
    return write


# ---------------------------------------------------------------- max_param


@pytest.mark.parametrize("v", [1.0, 1.2])
def test_max_param_passes_at_or_below_documented(repo, v):
    root = repo("config/nav2_params.yaml", NAV2.format(v=v))
    r = run_max_param(mp(), root)
    assert r.outcome == "pass"
    assert r.message == f"configured {v:g} m/s ≤ documented max 1.2 m/s — source: {TF}"
    assert r.details["value"] == v and r.details["max"] == 1.2


def test_max_param_demo_pr2_drift(repo):
    root = repo("config/nav2_params.yaml", NAV2.format(v=1.22))
    r = run_max_param(mp(), root)
    assert r.outcome == "fail"
    assert r.message == "configured 1.22 m/s > documented max 1.2 m/s — source: Technical file TF-02 §3.1"
    assert "))" not in r.message


def test_max_param_plain_number_label(repo):
    root = repo("config/nav2_params.yaml", NAV2.format(v=2))
    r = run_max_param(MaxParamCheck(file="config/nav2_params.yaml", key=KEY, max=1.5), root)
    assert r.message == "configured 2 > max 1.5"  # no unit known: plain numbers, never a wrong unit


def test_max_param_json_and_list_index(repo):
    root = repo("config/limits.json", json.dumps({"drive": {"profiles": [{"v": 0.5}, {"v": 1.1}]}}))
    assert run_max_param(mp(file="config/limits.json", key="drive.profiles.1.v"), root).outcome == "pass"


def test_max_param_missing_file(repo):
    r = run_max_param(mp(file="config/missing.yaml"), repo.root)
    assert r.outcome == "fail" and r.message == "file not found: config/missing.yaml"


def test_max_param_missing_key(repo):
    root = repo("config/nav2_params.yaml", NAV2.format(v=1.0))
    r = run_max_param(mp(key="controller_server.ros__parameters.FollowPath.max_vel_y"), root)
    assert r.outcome == "fail"
    assert r.message == ("key not found: controller_server.ros__parameters.FollowPath.max_vel_y "
                         "(no 'max_vel_y' under controller_server.ros__parameters.FollowPath)")


def test_max_param_not_a_number(repo):
    root = repo("config/nav2_params.yaml", NAV2.format(v='"fast"'))
    r = run_max_param(mp(), root)
    assert r.outcome == "fail" and "is not a number" in r.message


def test_max_param_unparseable(repo):
    root = repo("config/nav2_params.yaml", "a: [1, 2")
    r = run_max_param(mp(), root)
    assert r.outcome == "fail" and r.message.startswith("cannot parse config/nav2_params.yaml")


def test_lookup_dotted_top_level_message():
    assert lookup_dotted({"a": 1}, "b")[1] == "key not found: b (no 'b' under the top level)"


# ---------------------------------------------------------------- speed_field_bands


def test_required_distance_formula():
    # 1.2·(0.12+0.08) + 1.2²/(2·0.7) + 0.05
    assert required_stopping_distance(1.2, 0.12, 0.08, 0.7, 0.05) == pytest.approx(1.31857, abs=1e-5)


def test_bands_pass_at_documented_max(repo):
    root = repo("config/safety_fields.yaml", FIELDS)
    r = run_speed_field_bands(sfb(1.2), root)
    assert r.outcome == "pass"
    assert r.message == ("speed bands cover 0–1.2 m/s; smallest margin 0.031 m in band 3 at 1.2 m/s. "
                         "Analytic: confirm with a physical stopping test")
    bands = r.details["bands"]
    assert [b["band"] for b in bands] == [1, 2, 3]
    assert [b["v_min"] for b in bands] == [0.0, 0.3, 0.8]
    assert bands[2]["required_m"] == pytest.approx(1.3186, abs=1e-4)
    assert bands[2]["margin_m"] == pytest.approx(0.0314, abs=1e-4)
    assert all(b["ok"] for b in bands) and r.details["gaps"] == []


def test_bands_demo_pr1_documented_max_raised(repo):
    root = repo("config/safety_fields.yaml", FIELDS)
    r = run_speed_field_bands(sfb(1.3), root)
    assert r.outcome == "fail"
    assert r.message == "no protective field covers 1.2–1.3 m/s"
    assert r.details["gaps"] == [{"from": 1.2, "to": 1.3, "min_stop_field_m": 1.5171}]


def test_band_too_small_names_band(repo):
    root = repo("config/safety_fields.yaml", FIELDS.replace("stop_field_m: 1.35", "stop_field_m: 1.25"))
    r = run_speed_field_bands(sfb(1.2), root)
    assert r.outcome == "fail"
    assert r.message == ("band 3 (0.8–1.2 m/s): required stopping distance 1.319 m exceeds "
                         "protective field 1.25 m — margin -0.069 m")
    assert [b["ok"] for b in r.details["bands"]] == [True, True, False]


def test_v_min_gap_in_the_middle(repo):
    text = FIELDS.replace("{v_max: 1.2, stop_field_m: 1.35}", "{v_min: 0.9, v_max: 1.2, stop_field_m: 1.35}")
    r = run_speed_field_bands(sfb(1.2), repo("config/safety_fields.yaml", text))
    assert r.outcome == "fail" and r.message == "no protective field covers 0.8–0.9 m/s"


def test_overlapping_bands_with_hysteresis_pass(repo):
    text = FIELDS.replace("{v_max: 0.8, stop_field_m: 0.80}", "{v_min: 0.25, v_max: 0.8, stop_field_m: 0.80}") \
                 .replace("{v_max: 1.2, stop_field_m: 1.35}", "{v_min: 0.75, v_max: 1.2, stop_field_m: 1.35}")
    assert run_speed_field_bands(sfb(1.2), repo("config/safety_fields.yaml", text)).outcome == "pass"


def test_unordered_bands_without_v_min(repo):
    text = FIELDS.replace("{v_max: 0.8, stop_field_m: 0.80}", "{v_max: 0.2, stop_field_m: 0.80}")
    r = run_speed_field_bands(sfb(1.2), repo("config/safety_fields.yaml", text))
    assert r.outcome == "fail"
    assert "band 2: v_max 0.2 is not above the previous band's v_max 0.3" in r.message


def test_invalid_field_file_lists_problems(repo):
    r = run_speed_field_bands(sfb(1.2), repo("config/safety_fields.yaml", "response_time_s: -1\nbands: []\n"))
    assert r.outcome == "fail"
    for frag in ("invalid field-set file config/safety_fields.yaml", "response_time_s must be a number ≥ 0",
                 "brake_engage_s", "decel_at_max_payload_mps2 must be a positive number", "bands must be a non-empty list"):
        assert frag in r.message


def test_field_file_missing(repo):
    r = run_speed_field_bands(sfb(1.2), repo.root)
    assert r.outcome == "fail" and r.message == "file not found: config/safety_fields.yaml"


@pytest.mark.parametrize("intervals,limit,gaps", [
    ([(0, 0.3), (0.3, 0.8), (0.8, 1.2)], 1.2, []),
    ([(0, 0.3), (0.3, 0.8), (0.8, 1.2)], 1.3, [(1.2, 1.3)]),
    ([(0, 0.3), (0.4, 1.2)], 1.2, [(0.3, 0.4)]),
    ([(0.1, 1.2)], 1.2, [(0, 0.1)]),
    ([(0, 0.5), (0.4, 1.0), (0.9, 1.5)], 1.2, []),
    ([(0, 0.3), (1.0, 2.0)], 0.8, [(0.3, 0.8)]),
])
def test_coverage_gaps(intervals, limit, gaps):
    got = coverage_gaps(intervals, limit)
    assert len(got) == len(gaps)
    for (a, b), (c, d) in zip(got, gaps):
        assert a == pytest.approx(c) and b == pytest.approx(d)


# ---------------------------------------------------------------- suggested fixes (calculated, demo numbers)

from foretell.checks import max_speed_for_field, round_down, round_up  # noqa: E402


def test_max_speed_for_field_demo_top_band():
    v = max_speed_for_field(1.35, 0.12, 0.08, 0.70, 0.05)
    assert v == pytest.approx(1.2163, abs=1e-4)
    assert required_stopping_distance(v, 0.12, 0.08, 0.70, 0.05) == pytest.approx(1.35)
    assert round_down(v) == pytest.approx(1.21)
    assert max_speed_for_field(0.04, 0.12, 0.08, 0.70, 0.05) == 0.0


def test_rounding_is_conservative():
    assert round_up(1.5171) == pytest.approx(1.52) and round_up(1.52) == pytest.approx(1.52)
    assert round_down(1.2163) == pytest.approx(1.21) and round_down(1.21) == pytest.approx(1.21)


def test_fix_for_uncovered_range_demo_pr1(repo):
    r = run_speed_field_bands(sfb(1.3), repo("config/safety_fields.yaml", FIELDS))
    assert r.details["gaps"][0]["min_stop_field_m"] == pytest.approx(1.5171, abs=1e-4)
    assert r.details["fixes"] == ["Fix: add a field set for 1.2–1.3 m/s with stop field ≥ 1.52 m, "
                                  "or keep max speed ≤ 1.2 m/s"]
    assert r.details["bands"][2]["max_supported_speed_mps"] == pytest.approx(1.2163, abs=1e-4)


def test_fix_for_middle_gap_has_no_max_speed_option(repo):
    text = FIELDS.replace("{v_max: 1.2, stop_field_m: 1.35}", "{v_min: 0.9, v_max: 1.2, stop_field_m: 1.35}")
    r = run_speed_field_bands(sfb(1.2), repo("config/safety_fields.yaml", text))
    # 0.9·0.2 + 0.81/1.4 + 0.05 = 0.8086 m -> 0.81 m
    assert r.details["fixes"] == ["Fix: add a field set for 0.8–0.9 m/s with stop field ≥ 0.81 m"]


def test_fix_for_band_too_short(repo):
    r = run_speed_field_bands(sfb(1.2), repo("config/safety_fields.yaml", FIELDS.replace("stop_field_m: 1.35", "stop_field_m: 1.25")))
    # v²/1.4 + 0.2v + 0.05 = 1.25  ->  v² + 0.28v - 1.68 = 0  ->  v ≈ 1.1637 m/s; 1.2 m/s needs 1.3186 m -> 1.32 m
    assert r.details["bands"][2]["max_supported_speed_mps"] == pytest.approx(1.1637, abs=1e-4)
    assert r.details["fixes"] == ["Fix: band 3's 1.25 m field supports up to 1.16 m/s; lower its v_max to ≤ 1.16 m/s "
                                  "or enlarge the stop field to ≥ 1.32 m"]


def test_no_fixes_when_passing(repo):
    assert run_speed_field_bands(sfb(1.2), repo("config/safety_fields.yaml", FIELDS)).details["fixes"] == []
