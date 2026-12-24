"""The dashboard's demo tickets, run through the real pipeline."""

import re
import tomllib
from pathlib import Path

import pytest
from test_api import api, runbooks  # noqa: F401  (fixtures)

ROOT = Path(__file__).resolve().parents[2]
EXPECTED = {"ORD-99421": "RESOLVED", "ORD-99500": "AWAITING_APPROVAL",
            "ORD-99610": "ESCALATED", "ORD-99730": "AWAITING_APPROVAL"}


def scenarios():
    source = (ROOT / "ui" / "app.py").read_text()
    block = source[source.index("SCENARIOS = {"):]
    namespace = {}
    exec(block[:block.index("\n}\n") + 3], namespace)  # nosec B102 - our own literal
    return [t for t in namespace["SCENARIOS"].values() if t]


@pytest.mark.parametrize("ticket", scenarios(), ids=lambda t: re.search(r"ORD-\d+", t).group())
def test_each_demo_ticket_shows_masking_and_reaches_its_outcome(api, ticket):
    order = re.search(r"ORD-\d+", ticket).group()
    result = api.post("/incidents", json={"incident_id": "demo", "text": ticket}).json()
    assert result["status"] == EXPECTED[order], result["escalation_reason"]
    assert re.search(r"<(NAME|EMAIL|PHONE)_\d>", result["redacted_text"])
    assert "@example.com" not in result["redacted_text"]


def test_local_runs_send_no_usage_statistics():
    config = tomllib.loads((ROOT / ".streamlit" / "config.toml").read_text())
    assert config["browser"]["gatherUsageStats"] is False
