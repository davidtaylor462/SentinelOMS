"""HTTP gateway for incidents and approval decisions.

There is no authentication: the approver is whatever name the caller sends.
"""

import os
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, StringConstraints

from agents.graph import DuplicateIncident, NotAwaitingApproval, Pipeline, UnknownIncident
from agents.llm import build_model
from agents.oms_client import OmsClient
from agents.rag_retriever import HybridRetriever
from agents.schemas import Incident
from agents.state import IncidentResult
from integrations.jira_client import JiraClient
from integrations.pagerduty_client import PagerDutyClient
from integrations.slack_notifier import SlackNotifier
from observability.tracer import build_tracer

_KNOWLEDGE_BASE = Path(__file__).resolve().parents[2] / "knowledge_base"
_ERRORS = {
    UnknownIncident: (404, "UNKNOWN_INCIDENT"),
    DuplicateIncident: (409, "DUPLICATE_INCIDENT"),
    NotAwaitingApproval: (409, "NOT_AWAITING_APPROVAL"),
}


class DecisionRequest(BaseModel):
    approved: bool
    approver: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


def _default_pipeline() -> Pipeline:
    oms = OmsClient(httpx.Client(base_url=os.environ.get("OMS_URL", "http://127.0.0.1:8000"), timeout=10))
    return Pipeline(oms, build_model(os.environ), HybridRetriever(_KNOWLEDGE_BASE), jira=JiraClient(),
                    slack=SlackNotifier(), pagerduty=PagerDutyClient(), tracer=build_tracer(os.environ),
                    checkpoint_path=os.environ.get("SENTINEL_CHECKPOINTS", "sentinel_checkpoints.sqlite"))


def create_app(pipeline: Pipeline | None = None) -> FastAPI:
    pipeline = pipeline or _default_pipeline()
    app = FastAPI(title="SentinelOMS")

    async def fail(_: Request, error: Exception) -> JSONResponse:
        status, code = _ERRORS[type(error)]
        return JSONResponse({"code": code, "message": str(error)}, status)

    for error_type in _ERRORS:
        app.add_exception_handler(error_type, fail)

    # Plain `def`: these block on model and OMS calls, so they run in the thread pool.
    @app.post("/incidents", status_code=201)
    def submit(incident: Incident) -> IncidentResult:
        return pipeline.submit(incident)

    @app.get("/incidents/{incident_id}")
    def get(incident_id: str) -> IncidentResult:
        return pipeline.get(incident_id)

    @app.post("/incidents/{incident_id}/decision")
    def decide(incident_id: str, body: DecisionRequest) -> IncidentResult:
        return pipeline.decide(incident_id, body.approved, body.approver)

    return app
