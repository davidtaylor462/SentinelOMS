import inspect
import json

from test_api import TICKET, api, runbooks  # noqa: F401  (fixtures)

from api.app import create_app

PII = "Riley Chen riley@example.com 555-0105, 15 Placeholder Court, Fairmont"
NODES = ["classify", "retrieve", "investigate", "resolve", "notify"]


def lines(response):
    return [json.loads(line) for line in response.text.splitlines()]


def stream(api, **ticket):
    return lines(api.post("/incidents/stream", json=TICKET | ticket))


def test_stream_sends_each_step_then_the_result(api):
    events = stream(api)
    assert [e["step"]["node"] for e in events[:-1]] == NODES
    assert all(e["step"]["ms"] >= 0 for e in events[:-1])
    assert events[0]["step"]["detail"].startswith("BOPIS_SLA_RISK")
    assert events[-1]["result"]["status"] == "AWAITING_APPROVAL"


def test_duplicate_incident_is_one_error_line(api):
    stream(api)
    events = stream(api)
    assert len(events) == 1 and events[0]["error"]["code"] == "DUPLICATE_INCIDENT"


def test_result_shows_what_the_model_saw_without_customer_data(api):
    events = stream(api, text=f"{TICKET['text']}. {PII}")
    result = events[-1]["result"]
    assert "<NAME_" in result["redacted_text"] and "pickup not staged" in result["redacted_text"]
    assert "store.pick_short" in result["evidence"]
    assert result["checks"] and result["created_at"] and result["processing_ms"] > 0
    for secret in ("Riley", "riley@", "555-0105", "Placeholder"):
        assert secret not in json.dumps(events), secret


def test_approver_is_on_the_result(api):
    stream(api)
    body = {"approved": True, "approver": "ops-lead"}
    assert api.post("/incidents/i1/decision", json=body).json()["approver"] == "ops-lead"


def test_list_filters_by_status(api):
    assert api.get("/incidents").json() == []
    stream(api)
    stream(api, incident_id="i2", text="ORD-99610 capture failed for the second shipment")
    assert {r["incident_id"] for r in api.get("/incidents").json()} == {"i1", "i2"}
    waiting = api.get("/incidents", params={"status": "AWAITING_APPROVAL"}).json()
    assert [r["incident_id"] for r in waiting] == ["i1"]


def test_health(api):
    assert api.get("/health").json() == {"status": "ok"}


def test_runbook_text_by_citation_id(api):
    sections = api.get("/runbooks").json()
    assert "approval" in sections["sop_bopis_sla_reroute.md#Resolution"]


def test_health_does_not_wait_for_a_worker_thread():
    app = create_app(pipeline=object(), tokens="")
    health = next(r for r in app.routes if getattr(r, "path", None) == "/health")
    assert inspect.iscoroutinefunction(health.endpoint)
