import os
from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from test_metrics import escalation, result, run

pytest.importorskip("deepeval")


class Verdicts(BaseModel):
    ok: bool


class FakeClient:
    """Answers any schema with the smallest valid object DeepEval's metrics accept."""

    def __init__(self, stop_reason="end_turn", fail=False):
        self.requests, self.stop_reason, self.fail = [], stop_reason, fail
        self.beta = SimpleNamespace(messages=self)

    def create(self, **request):
        self.requests.append(request)
        if self.fail:
            raise ConnectionError("down")
        schema = request["output_config"]["format"]["schema"]
        return SimpleNamespace(
            stop_reason=self.stop_reason,
            content=[SimpleNamespace(type="text", text=_instance(schema, schema))])


def _instance(schema, root):
    import json

    def build(node):
        if "enum" in node:
            return node["enum"][0]
        if "$ref" in node:
            return build(root["$defs"][node["$ref"].split("/")[-1]])
        if "anyOf" in node:
            return build(node["anyOf"][0])
        if node.get("type") == "object":
            return {k: build(v) for k, v in node.get("properties", {}).items()}
        if node.get("type") == "array":
            return ["yes"] if node["items"].get("type") == "string" else [build(node["items"])]
        return {"string": "yes", "boolean": True, "integer": 10, "number": 10}[node["type"]]

    return json.dumps(build(schema))


def test_telemetry_is_off():
    import evals.judge  # noqa: F401

    assert os.environ["DEEPEVAL_TELEMETRY_OPT_OUT"] == "YES"


def test_adapter_returns_the_schema_deepeval_asks_for():
    from evals.judge import AnthropicJudge

    client = FakeClient()
    answer = AnthropicJudge(client, "claude-opus-5-6").generate("grade this", schema=Verdicts)
    assert answer == Verdicts(ok=True)
    request = client.requests[0]
    assert request["model"] == "claude-opus-5-6" and request["fallbacks"] == "default"
    assert not {"temperature", "tool_choice", "thinking"} & set(request)


def test_adapter_rejects_a_refusal():
    from evals.judge import AnthropicJudge

    with pytest.raises(RuntimeError):
        AnthropicJudge(FakeClient("refusal"), "m").generate("x", schema=Verdicts)


def explained():
    return run(briefing="Ticket: stuck", result=result(root_cause="Webhook timed out."))


def test_judge_scores_explained_cases_only():
    from evals.judge import judge

    client = FakeClient()
    grades = judge([explained(), escalation()], client, "claude-opus-5-6")
    assert list(grades) == ["A"]
    assert all(isinstance(v, float) for v in grades["A"].values())
    assert any("Webhook timed out." in r["messages"][0]["content"] for r in client.requests)


def test_judge_failure_is_none_not_a_score():
    from evals.judge import judge

    assert judge([explained()], FakeClient(fail=True), "m") == {
        "A": {"faithfulness": None, "resolution_quality": None}}


def test_a_blank_explanation_is_ungraded_not_skipped():
    from evals.judge import judge

    blank = run(briefing="Ticket: stuck", result=result(root_cause=""))
    assert judge([blank], FakeClient(), "m") == {
        "A": {"faithfulness": None, "resolution_quality": None}}


def test_an_explanation_with_no_claims_is_not_faithful():
    from evals.judge import judge

    class NoClaims(FakeClient):
        def create(self, **request):
            response = super().create(**request)
            text = response.content[0].text
            response.content[0].text = text.replace('"claims": ["yes"]', '"claims": []').replace(
                '"verdicts": [{"verdict": "yes", "reason": "yes"}]', '"verdicts": []')
            return response

    assert judge([explained()], NoClaims(), "m")["A"]["faithfulness"] is None
