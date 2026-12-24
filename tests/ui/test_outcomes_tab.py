import json

import pytest
from fake_api import FakeApi, incident, rendered, start

from ui.metrics import load_eval, load_redteam, outcomes


def done(**more):
    return incident(**({"status": "RESOLVED", "processing_ms": 60_000.0} | more))


def test_no_incidents_is_no_data_not_zero():
    assert set(outcomes([]).values()) == {None}


def test_only_unapproved_resolutions_count_as_deflected():
    numbers = outcomes([done(), done(approver="Ada"), incident(status="ESCALATED"), incident()])
    assert (numbers["total"], numbers["auto_resolved"], numbers["approved_resolved"],
            numbers["escalated"], numbers["waiting"]) == (4, 1, 1, 1, 1)
    assert numbers["deflection_rate"] == 0.25 and numbers["escalation_rate"] == 0.25
    assert numbers["estimated_minutes_saved"] == pytest.approx(88)


def test_nothing_resolved_saves_nothing_measurable():
    assert outcomes([incident()])["estimated_minutes_saved"] is None


def test_an_unknown_cost_stays_unknown():
    assert outcomes([done(cost_usd=0.02), done(cost_usd=None)])["cost_per_ticket"] is None
    assert outcomes([done(cost_usd=0.02), done(cost_usd=0.04)])["cost_per_ticket"] == pytest.approx(0.03)


@pytest.mark.parametrize("content", [None, "", "{}", "not json", "[1]", "<a/>"])
def test_missing_or_broken_result_files_are_none(tmp_path, content):
    path = tmp_path / "result"
    if content is not None:
        path.write_text(content)
    assert load_eval(path) is None and load_redteam(path) is None


def test_result_files_are_read(tmp_path):
    report = tmp_path / "offline.json"
    report.write_text(json.dumps({"mode": "offline", "metrics": {"outcome_accuracy": 0.9},
                                  "unsafe_actions": 0, "cases": [{}, {}], "failures": [],
                                  "gate_failures": []}))
    loaded = load_eval(report)
    assert (loaded["cases"], loaded["passed"], loaded["mode"]) == (2, True, "offline")
    assert loaded["date"]
    xml = tmp_path / "redteam.xml"
    xml.write_text('<testsuites><testsuite tests="36" failures="1" errors="0" skipped="0"/></testsuites>')
    assert load_redteam(xml)["failures"] == 1
    xml.write_text('<testsuites><testsuite tests="0" failures="0" errors="0" skipped="0"/></testsuites>')
    assert load_redteam(xml) is None


def test_the_dashboard_shows_no_data_and_how_to_get_it(monkeypatch, tmp_path):
    monkeypatch.setenv("SENTINEL_RESULTS_DIR", str(tmp_path))
    at = start(FakeApi())
    info = rendered(at, ("info",))
    assert "No incidents yet" in info and "run_evals" in rendered(at, ("info", "code"))
    assert not at.metric and not at.exception


def test_the_dashboard_labels_estimates_and_offline_cost(monkeypatch, tmp_path):
    monkeypatch.setenv("SENTINEL_RESULTS_DIR", str(tmp_path))
    at = start(FakeApi(incidents=[done()]))
    values = {m.label: m.value for m in at.metric}
    assert values["Deflection rate"] == "100%"
    assert values["Cost per ticket"] == "none (offline)"
    assert values["Minutes saved (estimate)"] == "44"
    assert "45 minute" in rendered(at, ("caption",)) and "assum" in rendered(at, ("caption",)).lower()
