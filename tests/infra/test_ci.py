import re
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).parents[2] / ".github" / "workflows" / "ci.yml"


def load():
    return yaml.safe_load(WORKFLOW.read_text())


def steps():
    return [step for job in load()["jobs"].values() for step in job["steps"]]


def test_workflow_can_only_read_the_repository():
    workflow = load()
    assert workflow["permissions"] == {"contents": "read"}
    assert all("permissions" not in job for job in workflow["jobs"].values())


def test_actions_are_pinned_to_a_commit_and_images_to_a_digest():
    assert all(re.search(r"@[0-9a-f]{40}$", s["uses"]) for s in steps() if "uses" in s)
    images = re.findall(r"(?:aquasec/trivy|yannh/kubeconform)\S*", WORKFLOW.read_text())
    assert images and all("@sha256:" in image for image in images)


def test_every_gate_the_plan_names_runs_and_nothing_calls_a_paid_model():
    commands = "\n".join(s.get("run", "") for s in steps())
    for gate in ("ruff check", "pytest", "bandit -r src ui evals -ll", "pip-audit",
                 "evals.run_evals", "security_redteam_test.py", "trivy", "kubeconform"):
        assert gate in commands, gate
    text = WORKFLOW.read_text()
    assert "--live" not in text and "secrets." not in text and "ANTHROPIC_API_KEY" not in text
