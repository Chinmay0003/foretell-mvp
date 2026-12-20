"""Static checks on action.yml and the example workflows."""

import re
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).parent.parent
ACTION = yaml.safe_load((ROOT / "action.yml").read_text())
EXAMPLES = ROOT / "examples" / "workflows"


def steps():
    return ACTION["runs"]["steps"]


def names():
    return [s["name"] for s in steps()]


def test_composite_and_step_order():
    assert ACTION["runs"]["using"] == "composite"
    assert names() == ["Set up Python", "Install Foretell", "Run tests", "Fetch baseline", "Evaluate",
                       "Upload report", "Write comment", "Post comment", "Update baseline branch", "Foretell result"]


def test_inputs():
    assert set(ACTION["inputs"]) == {"mode", "config", "results-command", "out", "csv-delimiter", "python-version",
                                     "baseline-branch", "publish-report", "artifact-name", "github-token",
                                     "comment-author", "pip-args"}
    text = (ROOT / "action.yml").read_text()
    for name in ACTION["inputs"]:
        assert f"inputs.{name}" in text, f"input {name} is never used"
    assert ACTION["inputs"]["publish-report"]["default"] == "false"


def test_evaluate_never_fails_and_later_steps_always_run():
    by = {s["name"]: s for s in steps()}
    assert "set +e" in by["Evaluate"]["run"] and by["Evaluate"]["run"].rstrip().endswith("exit 0")
    for name in ("Upload report", "Write comment", "Post comment", "Update baseline branch", "Foretell result"):
        assert by[name]["if"].startswith("always()"), name
    assert by["Upload report"]["uses"].startswith("actions/upload-artifact@v4")
    assert "steps.upload.outputs.artifact-url" in by["Write comment"]["env"]["REPORT_URL"]
    assert "exit \"$EXIT_CODE\"" in by["Foretell result"]["run"]


def test_baseline_recorded_before_failing_on_main():
    order = names()
    assert order.index("Update baseline branch") < order.index("Foretell result")
    cond = {s["name"]: s for s in steps()}["Update baseline branch"]["if"]
    assert "inputs.mode == 'main'" in cond and "!= '2'" in cond


def test_installs_from_pinned_action_checkout():
    install = {s["name"]: s for s in steps()}["Install Foretell"]
    assert install["env"]["ACTION_PATH"] == "${{ github.action_path }}"
    assert '"$ACTION_PATH"' in install["run"]


def test_no_expression_injection_in_scripts():
    # Inputs reach scripts only through env, never by ${{ }} inside run:
    for s in steps():
        assert "${{" not in s.get("run", ""), s["name"]


def load_workflow(name):
    data = yaml.safe_load((EXAMPLES / name).read_text())
    data["on"] = data.pop(True, data.get("on"))  # PyYAML reads the key `on` as True
    return data


@pytest.mark.parametrize("name", ["foretell-pr.yml", "foretell-pr-ubuntu.yml"])
def test_pr_workflows(name):
    wf = load_workflow(name)
    assert wf["on"] == "pull_request"
    assert wf["permissions"] == {"contents": "read", "pull-requests": "write"}
    job = wf["jobs"]["foretell"]
    assert job["name"] == "Foretell"  # the check name to make required
    assert wf["concurrency"]["cancel-in-progress"] is True


def test_self_hosted_pr_example_guards_against_forks():
    wf = load_workflow("foretell-pr.yml")
    job = wf["jobs"]["foretell"]
    assert job["runs-on"] == ["self-hosted"]
    assert job["if"] == "github.event.pull_request.head.repo.full_name == github.repository"
    assert "Never use self-hosted runners for fork PRs on public repos" in (EXAMPLES / "foretell-pr.yml").read_text()


def test_ubuntu_pr_example_runs_tests_through_the_action():
    job = load_workflow("foretell-pr-ubuntu.yml")["jobs"]["foretell"]
    assert job["runs-on"] == "ubuntu-latest" and "if" not in job
    action = [s for s in job["steps"] if "foretell@" in s.get("uses", "")][0]
    assert "--junitxml=build/test_results/" in action["with"]["results-command"]


@pytest.mark.parametrize("name", ["foretell-main.yml", "foretell-main-ubuntu.yml"])
def test_main_workflows(name):
    wf = load_workflow(name)
    assert wf["on"] == {"push": {"branches": ["main"]}}
    assert wf["permissions"] == {"contents": "write"}
    assert wf["concurrency"] == {"group": "foretell-baseline", "cancel-in-progress": False}
    action = [s for s in wf["jobs"]["foretell"]["steps"] if "foretell@" in s.get("uses", "")][0]
    assert action["with"]["mode"] == "main"


def test_examples_pin_a_version():
    for f in EXAMPLES.glob("*.yml"):
        assert re.search(r"uses: [\w-]+/foretell@v\d+\.\d+\.\d+", f.read_text()), f.name
