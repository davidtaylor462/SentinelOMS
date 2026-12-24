import json

import pytest
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from test_api import TICKET, api, runbooks  # noqa: F401  (fixtures)

from api.app import create_app
from api.auth import parse_tokens
from observability.tracer import Tracer

TOKENS = "v-secret:viewer:Vic,o-secret:operator:Olu,a-secret:approver:Ada"


def bearer(token):
    return {"Authorization": f"Bearer {token}-secret"}


@pytest.fixture
def guarded(api):
    return TestClient(create_app(api.app.state.pipeline, tokens=TOKENS))


def test_without_tokens_the_api_is_open(api):
    assert api.get("/incidents").status_code == 200
    assert api.get("/me").json() == {"role": None, "name": None}


@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer nope"},
                                     {"Authorization": "a-secret"}, {"Authorization": "Bearer "}])
def test_missing_or_wrong_token_is_401(guarded, headers):
    for response in (guarded.get("/incidents", headers=headers), guarded.get("/me", headers=headers),
                     guarded.post("/incidents", json=TICKET, headers=headers)):
        assert response.status_code == 401
        assert "secret" not in response.text


def test_health_needs_no_token(guarded):
    assert guarded.get("/health").status_code == 200


def test_roles(guarded):
    assert guarded.get("/incidents", headers=bearer("v")).status_code == 200
    for path in ("/incidents", "/incidents/stream"):
        assert guarded.post(path, json=TICKET, headers=bearer("v")).status_code == 403
    assert guarded.post("/incidents", json=TICKET, headers=bearer("o")).status_code == 201
    decision = guarded.post("/incidents/i1/decision", json={"approved": True}, headers=bearer("o"))
    assert decision.status_code == 403
    assert guarded.get("/me", headers=bearer("a")).json() == {"role": "approver", "name": "Ada"}


def test_the_token_names_the_approver(guarded):
    guarded.post("/incidents", json=TICKET, headers=bearer("o"))
    body = {"approved": True, "approver": "someone-else"}
    decided = guarded.post("/incidents/i1/decision", json=body, headers=bearer("a"))
    assert decided.json()["approver"] == "Ada"


def test_open_api_still_needs_a_name(api):
    api.post("/incidents", json=TICKET)
    assert api.post("/incidents/i1/decision", json={"approved": True}).status_code == 422


@pytest.mark.parametrize("value", [
    "secret", "secret:boss:Ann", "secret:viewer:", ":viewer:Ann", "a:viewer:x,a:approver:y"])
def test_malformed_tokens_stop_startup(api, value):
    with pytest.raises(ValueError) as error:
        create_app(api.app.state.pipeline, tokens=value)
    assert "secret" not in str(error.value)


def test_tokens_from_the_environment(api, monkeypatch):
    monkeypatch.setenv("SENTINEL_TOKENS", TOKENS)
    assert TestClient(create_app(api.app.state.pipeline)).get("/incidents").status_code == 401


def test_tokens_never_reach_spans(api):
    spans = InMemorySpanExporter()
    api.app.state.pipeline.tracer = Tracer([spans])
    client = TestClient(create_app(api.app.state.pipeline, tokens=TOKENS))
    client.post("/incidents", json=TICKET, headers=bearer("o"))
    assert spans.get_finished_spans()
    assert "secret" not in json.dumps([dict(s.attributes) for s in spans.get_finished_spans()])


def test_a_token_setting_with_no_entries_stops_startup():
    with pytest.raises(ValueError):
        parse_tokens(" , ")
    assert parse_tokens("") == {} and parse_tokens("  ") == {}
