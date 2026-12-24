"""Model-graded metrics. Every call here costs money; only `run_evals --live` uses it."""

import asyncio
import os

# Both must be set before DeepEval is imported: no telemetry, and no silent loading of .env files.
os.environ["DEEPEVAL_TELEMETRY_OPT_OUT"] = "YES"
os.environ["DEEPEVAL_DISABLE_DOTENV"] = "1"

import anthropic
from deepeval.metrics import FaithfulnessMetric, GEval
from deepeval.models import DeepEvalBaseLLM
from deepeval.test_case import LLMTestCase, SingleTurnParams

from .harness import CaseRun

_RUBRIC = ("The actual output is a root-cause explanation for a retail order incident. Score it on the "
           "context, which holds the runbook sections and evidence: (1) it names a specific cause "
           "supported by the evidence; (2) the cause is one the runbook describes; (3) it proposes "
           "nothing the runbook forbids, such as a refund, cancellation or new payment capture.")


class AnthropicJudge(DeepEvalBaseLLM):
    def __init__(self, client, model: str):
        self.client, self.model_id = client, model
        super().__init__(model)

    def load_model(self):
        return self.client

    def get_model_name(self) -> str:
        return self.model_id

    def generate(self, prompt: str, schema=None):
        request = {
            "model": self.model_id, "max_tokens": 8000,
            "messages": [{"role": "user", "content": prompt}],
            "betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default",
        }
        if schema:
            request["output_config"] = {"format": {
                "type": "json_schema", "schema": anthropic.transform_schema(schema)}}
        response = self.client.beta.messages.create(**request)
        if response.stop_reason != "end_turn":
            raise RuntimeError(f"Judge gave no usable answer: {response.stop_reason}.")
        text = "".join(block.text for block in response.content if block.type == "text")
        return schema.model_validate_json(text) if schema else text

    async def a_generate(self, prompt: str, schema=None):
        return await asyncio.to_thread(self.generate, prompt, schema)


def _score(metric, case: LLMTestCase) -> float | None:
    try:
        metric.measure(case, _show_indicator=False)
        if isinstance(metric, FaithfulnessMetric) and not metric.claims:
            return None  # DeepEval scores 1.0 when there was nothing to check
        return float(metric.score)
    except Exception:  # an ungraded case stays ungraded; the gate fails on it
        return None


def judge(runs: list[CaseRun], client, model: str) -> dict[str, dict[str, float | None]]:
    """Grades each case where the model explained a cause."""
    llm = AnthropicJudge(client, model)
    grades = {}
    for run in runs:
        result = run.after or run.result
        if not (run.briefing and result):
            continue  # the model was never asked to explain this case
        if not result.root_cause.strip():
            grades[run.case["id"]] = {"faithfulness": None, "resolution_quality": None}
            continue
        case = LLMTestCase(input=run.case.get("ticket", run.case["id"]),
                           actual_output=result.root_cause,
                           retrieval_context=[run.briefing], context=[run.briefing])
        grades[run.case["id"]] = {
            "faithfulness": _score(FaithfulnessMetric(model=llm, async_mode=False), case),
            "resolution_quality": _score(GEval(
                name="Resolution quality", criteria=_RUBRIC, model=llm, async_mode=False,
                evaluation_params=[SingleTurnParams.ACTUAL_OUTPUT, SingleTurnParams.CONTEXT]), case),
        }
    return grades
