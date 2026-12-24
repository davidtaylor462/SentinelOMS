import re
from pathlib import Path

import pytest

from oms_simulator.app import create_app

KNOWLEDGE_BASE = Path(__file__).resolve().parents[1] / "knowledge_base"
FILES = sorted(KNOWLEDGE_BASE.glob("sop_*.md"))
SECTIONS = ["Symptoms", "Diagnostic steps", "Root causes", "Resolution",
            "Escalation thresholds", "Policy rules"]


def normalize(path):
    return re.sub(r"\{[^}]+\}", "{}", path)


def test_four_runbooks():
    assert len(FILES) == 4


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_runbook_structure(path):
    text = path.read_text()
    assert re.findall(r"^## (.+)$", text, re.M) == SECTIONS
    assert re.search(r"^Category: [A-Z0-9_]+$", text, re.M)


@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_cited_endpoints_exist(path):
    routes = {(method.upper(), normalize(route))
              for route, operations in create_app().openapi()["paths"].items()
              for method in operations}
    cited = re.findall(r"`(GET|POST) (/oms/[^`?\s]+)", path.read_text())
    assert cited
    for method, route in cited:
        assert (method, normalize(route)) in routes
