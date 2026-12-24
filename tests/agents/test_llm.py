import json
from types import SimpleNamespace as NS

import anthropic
import httpx
import pytest

from agents.llm import ModelError
from agents.llm_live import LiveModel
from agents.llm_offline import OfflineModel
from agents.schemas import Category, Classification, Proposal

try:
    import httpx2
except ImportError:  # pragma: no cover
    httpx2 = httpx


def response(stop="end_turn", content=(), parsed=None):
    return NS(stop_reason=stop, content=list(content), parsed_output=parsed, model="m",
              usage=NS(input_tokens=10, output_tokens=5))


def tool_use(id, name, args):
    return NS(type="tool_use", id=id, name=name, input=args)


class FakeClient:
    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []
        self.beta = NS(messages=NS(parse=self._call, create=self._call))

    def _call(self, **request):
        self.requests.append(json.loads(json.dumps(request, default=repr)))
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply


class Tools:
    specs = [{"name": "get_order_lifecycle"}]

    def __init__(self):
        self.calls = []

    def call(self, name, args):
        self.calls.append(name)
        return f"result of {name}", False


def live(*replies):
    client = FakeClient(*replies)
    return LiveModel(client=client, model="claude-sonnet-5-6", fast_model="claude-haiku-5-5"), client


def test_auto_mode_without_credentials_is_offline():
    from agents.llm import build_model
    assert build_model({}).mode == "offline"


def test_auto_mode_with_key_is_live_and_offline_can_be_forced():
    from agents.llm import build_model
    assert build_model({"ANTHROPIC_API_KEY": "x"}).mode == "live"
    assert build_model({"ANTHROPIC_API_KEY": "x", "SENTINEL_LLM_MODE": "offline"}).mode == "offline"
    with pytest.raises(ValueError):
        build_model({"SENTINEL_LLM_MODE": "lvie"})


@pytest.mark.parametrize("text, category", [
    ("Order stuck in ALLOCATED, pick ticket webhook timing out", "ORDER_STUCK"),
    ("Negative ATP on sneakers, POS and ecom disagree", "INVENTORY_ATP_MISMATCH"),
    ("Capture failed on the second shipment, auth expired", "PAYMENT_CAPTURE_FAIL"),
    ("Pickup order not staged, associate cannot find item", "BOPIS_SLA_RISK"),
    ("The 3PL webhook returned 504", "3PL_WEBHOOK_TIMEOUT"),
    ("The coffee machine is broken", "UNKNOWN"),
])
def test_offline_classification(text, category):
    result, usage = OfflineModel().classify(text)
    assert result.category == category
    assert usage[0].model == "offline"


def test_live_request_shapes():
    classification = Classification(category=Category.UNKNOWN, summary="s")
    proposal = Proposal(root_cause="r", recommend_action=True, confidence=0.9, citations=[])
    def answer(result):
        return response(content=[NS(type="text", text=result.model_dump_json())])

    model, client = live(answer(classification), answer(proposal))
    assert model.classify("ticket")[0] == classification
    assert model.resolve("briefing")[0] == proposal
    fast, main = client.requests
    assert (fast["model"], fast["output_config"]["effort"]) == ("claude-haiku-5-5", "low")
    assert fast["output_config"]["format"]["type"] == "json_schema"
    assert "fallbacks" not in fast
    assert (main["model"], main["output_config"]["effort"]) == ("claude-sonnet-5-6", "medium")
    assert (main["fallbacks"], main["betas"]) == ("default", ["server-side-fallback-2026-07-01"])
    for request in client.requests:
        assert not {"tool_choice", "thinking", "temperature", "top_p", "top_k"} & set(request)


def test_live_tool_loop_returns_every_result_in_one_user_message():
    calls = [tool_use("a", "get_order_lifecycle", {}), tool_use("b", "query_webhook_logs", {})]
    model, client = live(response("tool_use", calls), response())
    tools = Tools()
    usage = model.investigate("briefing", tools)
    assert tools.calls == ["get_order_lifecycle", "query_webhook_logs"] and len(usage) == 2
    last = client.requests[-1]["messages"][-1]
    assert last["role"] == "user"
    assert [r["tool_use_id"] for r in last["content"]] == ["a", "b"]
    assert "<tool_data>" in last["content"][0]["content"]


@pytest.mark.parametrize("stop", ["refusal", "max_tokens", "schema_enforcement_failed"])
def test_bad_stop_reason_raises_and_runs_no_tool(stop):
    model, _ = live(response(stop, [tool_use("a", "get_order_lifecycle", {})]))
    tools = Tools()
    with pytest.raises(ModelError):
        model.investigate("briefing", tools)
    assert tools.calls == []
    with pytest.raises(ModelError):
        model.resolve("briefing")


@pytest.mark.parametrize("error", [
    anthropic.APIConnectionError(request=httpx2.Request("POST", "http://x")),
    TypeError("Could not resolve authentication method"),
    ValueError("cut off JSON"),
])
def test_call_failures_raise_model_error(error):
    model, _ = live(error)
    with pytest.raises(ModelError):
        model.classify("ticket")


def test_loop_stops_after_six_turns():
    model, client = live(response("tool_use", [tool_use("a", "get_order_lifecycle", {})]))
    with pytest.raises(ModelError):
        model.investigate("briefing", Tools())
    assert len(client.requests) == 6
