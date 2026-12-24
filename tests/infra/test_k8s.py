"""Static checks on the Kubernetes manifests."""

from pathlib import Path

import pytest
import yaml

K8S = Path(__file__).resolve().parents[2] / "infra" / "k8s"
KUSTOMIZATION = yaml.safe_load((K8S / "kustomization.yaml").read_text())
OBJECTS = [o for name in KUSTOMIZATION["resources"]
           for o in yaml.safe_load_all((K8S / name).read_text()) if o]
WORKLOADS = {o["metadata"]["name"]: o for o in OBJECTS if o["kind"] == "Deployment"}


def test_every_manifest_is_applied_and_every_service_runs():
    assert {p.name for p in K8S.glob("*.yaml")} - {"kustomization.yaml"} == set(KUSTOMIZATION["resources"])
    assert set(WORKLOADS) == {"oms", "api", "ui", "postgres", "qdrant", "phoenix"}


@pytest.mark.parametrize("name", sorted(WORKLOADS))
def test_workloads_are_locked_down(name):
    pod = WORKLOADS[name]["spec"]["template"]["spec"]
    assert pod["automountServiceAccountToken"] is False
    # Service links would inject PHOENIX_PORT and friends, which Phoenix reads as settings.
    assert pod["enableServiceLinks"] is False
    assert pod["securityContext"]["runAsNonRoot"] is True
    assert pod["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
    for container in pod["containers"]:
        assert container["securityContext"]["allowPrivilegeEscalation"] is False
        assert container["securityContext"]["capabilities"]["drop"] == ["ALL"]
        assert container["resources"]["requests"] and container["resources"]["limits"]
        assert container["readinessProbe"] and container["livenessProbe"]
        assert not container["image"].endswith(":latest") and ":" in container["image"]


@pytest.mark.parametrize("name", ["api", "oms", "postgres"])
def test_stateful_workloads_have_one_replica_and_never_overlap(name):
    spec = WORKLOADS[name]["spec"]
    assert spec["replicas"] == 1 and spec["strategy"]["type"] == "Recreate"


def test_secrets_are_referenced_never_written():
    assert not [o for o in OBJECTS if o["kind"] == "Secret"]
    for name, workload in WORKLOADS.items():
        for container in workload["spec"]["template"]["spec"]["containers"]:
            for env in container.get("env", []):
                if any(word in env["name"] for word in ("PASSWORD", "KEY", "TOKEN", "DATABASE_URL")):
                    assert "secretKeyRef" in env["valueFrom"], f"{name}: {env['name']}"


def test_nothing_is_exposed_outside_the_cluster():
    assert not [o for o in OBJECTS if o["kind"] == "Ingress"]
    for service in (o for o in OBJECTS if o["kind"] == "Service"):
        assert service["spec"].get("type", "ClusterIP") == "ClusterIP"


def test_traffic_is_denied_unless_listed():
    policies = {o["metadata"]["name"]: o["spec"] for o in OBJECTS if o["kind"] == "NetworkPolicy"}
    deny = policies["deny-all"]
    assert deny["podSelector"] == {} and set(deny["policyTypes"]) == {"Ingress", "Egress"}
    assert "ingress" not in deny and "egress" not in deny
