"""Static checks on what goes into the image and what the compose stack exposes."""

import re
import subprocess
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = (ROOT / "infra" / "Dockerfile").read_text()
COMPOSE = yaml.safe_load((ROOT / "infra" / "docker-compose.yml").read_text())


def test_the_build_context_is_an_allow_list():
    lines = [line for line in (ROOT / ".dockerignore").read_text().split("\n")
             if line and not line.startswith("#")]
    assert lines[0] == "*", "everything is excluded unless listed, so .git and .env never get in"
    assert {line[1:] for line in lines if line.startswith("!")} == {
        "src", "ui", ".streamlit", "knowledge_base", "pyproject.toml", "uv.lock"}


def test_the_image_runs_as_a_numeric_non_root_user():
    users = re.findall(r"^USER (\S+)", DOCKERFILE, re.M)
    assert users and users[-1].split(":")[0] == "10001"


def test_nothing_is_tagged_latest_or_untagged():
    images = [s["image"] for s in COMPOSE["services"].values()
              if "image" in s and not s["image"].startswith("sentinel-oms")]
    images += re.findall(r"^FROM (\S+)", DOCKERFILE, re.M)
    images += re.findall(r"--from=([\w./-]+[:/][\w./:-]+)", DOCKERFILE)
    assert len(images) >= 4
    for image in images:
        assert ":" in image and not image.endswith(":latest"), image


def test_ports_are_published_to_this_machine_only():
    ports = [p for s in COMPOSE["services"].values() for p in s.get("ports", [])]
    assert ports and all(p.startswith("127.0.0.1:") for p in ports)
    for name in ("postgres", "qdrant"):
        assert "ports" not in COMPOSE["services"][name]


def test_the_stack_is_free_unless_asked_and_quiet():
    services = COMPOSE["services"]
    assert services["api"]["environment"]["SENTINEL_LLM_MODE"] == "${SENTINEL_LLM_MODE:-offline}"
    assert services["qdrant"]["environment"]["QDRANT__TELEMETRY_DISABLED"] == "true"
    assert services["phoenix"]["environment"]["PHOENIX_TELEMETRY_ENABLED"] == "false"
    assert "SENTINEL_TOKEN" not in services["ui"]["environment"]


def test_phoenix_accepts_spans_and_stays_on_this_machine():
    phoenix = COMPOSE["services"]["phoenix"]
    # Recent Phoenix requires sign-in by default, which silently drops every span with a 401.
    assert phoenix["environment"]["PHOENIX_ENABLE_AUTH"] == "false"
    assert phoenix["ports"] == ["127.0.0.1:6006:6006"]


def test_services_wait_for_what_they_need():
    services = COMPOSE["services"]
    assert all("healthcheck" in s for s in services.values())
    assert set(services["api"]["depends_on"]) >= {"oms", "postgres", "qdrant"}
    assert all(d["condition"] == "service_healthy" for s in services.values()
               for d in s.get("depends_on", {}).values())


def ignored(path):
    return subprocess.run(["git", "check-ignore", "-q", "--no-index", path], cwd=ROOT).returncode == 0


def test_the_results_folder_exists_in_a_clone_but_its_files_are_not_committed():
    assert (ROOT / "evals" / "results" / ".gitkeep").exists()
    assert not ignored("evals/results/.gitkeep")
    assert ignored("evals/results/offline.json") and ignored(".streamlit/secrets.toml")


def test_secrets_and_local_data_inside_allowed_folders_stay_out_of_the_build():
    lines = (ROOT / ".dockerignore").read_text().splitlines()
    last_allow = max(i for i, line in enumerate(lines) if line.startswith("!"))
    assert {"**/.env*", "**/secrets.toml", "**/*.sqlite*", "**/traces*.jsonl"} <= set(lines[last_allow + 1:])
