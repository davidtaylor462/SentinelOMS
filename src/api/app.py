"""HTTP gateway for incidents and approval decisions.

Without `SENTINEL_TOKENS` there is no authentication: the approver is whatever name the caller sends.
"""

import json
import os
import queue
import threading
from pathlib import Path
from typing import Annotated

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, StringConstraints

from agents.graph import DuplicateIncident, NotAwaitingApproval, Pipeline, UnknownIncident
from agents.llm import build_model
from agents.oms_client import OmsClient
from agents.rag_retriever import HybridRetriever
from agents.schemas import Incident
from agents.state import IncidentResult
from api.auth import Caller, guard, parse_tokens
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
    # Ignored when the caller's token names them.
    approver: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)] | None = None


def _default_pipeline() -> Pipeline:
    oms = OmsClient(httpx.Client(base_url=os.environ.get("OMS_URL", "http://127.0.0.1:8000"), timeout=10))
    checkpointer = None
    if url := os.environ.get("DATABASE_URL"):
        from agents.checkpoints import postgres_checkpointer

        checkpointer = postgres_checkpointer(url)
    retriever = HybridRetriever(_KNOWLEDGE_BASE, os.environ.get("QDRANT_URL") or None)
    return Pipeline(oms, build_model(os.environ), retriever, checkpointer=checkpointer, jira=JiraClient(),
                    slack=SlackNotifier(), pagerduty=PagerDutyClient(), tracer=build_tracer(os.environ),
                    checkpoint_path=os.environ.get("SENTINEL_CHECKPOINTS", "sentinel_checkpoints.sqlite"))


def _events(pipeline: Pipeline, incident: Incident):
    events: queue.Queue = queue.Queue()

    def work() -> None:
        try:
            result = pipeline.submit(incident, on_step=lambda step: events.put({"step": step}))
            events.put({"result": result.model_dump(mode="json")})
        except DuplicateIncident as error:
            events.put({"error": {"code": _ERRORS[type(error)][1], "message": str(error)}})
        except Exception as error:  # type name only: messages may carry data
            events.put({"error": {"code": "INTERNAL", "message": type(error).__name__}})
        finally:
            events.put(None)

    # Its own thread, so the incident finishes even if the caller stops reading.
    threading.Thread(target=work).start()
    while (event := events.get()) is not None:
        yield json.dumps(event) + "\n"


def create_app(pipeline: Pipeline | None = None, tokens: str | None = None) -> FastAPI:
    callers = parse_tokens(os.environ.get("SENTINEL_TOKENS", "") if tokens is None else tokens)
    pipeline = pipeline or _default_pipeline()
    app = FastAPI(title="SentinelOMS")
    app.state.pipeline = pipeline
    viewer, operator, approver = (guard(callers, role) for role in ("viewer", "operator", "approver"))

    async def fail(_: Request, error: Exception) -> JSONResponse:
        status, code = _ERRORS[type(error)]
        return JSONResponse({"code": code, "message": str(error)}, status)

    for error_type in _ERRORS:
        app.add_exception_handler(error_type, fail)

    # Plain `def`: these block on model and OMS calls, so they run in the thread pool.
    @app.post("/incidents", status_code=201, dependencies=[operator])
    def submit(incident: Incident) -> IncidentResult:
        return pipeline.submit(incident)

    @app.post("/incidents/stream", dependencies=[operator])
    def submit_stream(incident: Incident) -> StreamingResponse:
        """One JSON line per finished step, then the result or an error."""
        return StreamingResponse(_events(pipeline, incident), media_type="application/x-ndjson")

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/runbooks", dependencies=[viewer])
    def runbooks() -> dict[str, str]:
        """Runbook text by citation id."""
        return {c.id: c.text for c in pipeline.retriever.chunks}

    @app.get("/me")
    def me(caller: Caller | None = viewer) -> dict[str, str | None]:
        return {"role": caller and caller.role, "name": caller and caller.name}

    @app.get("/incidents", dependencies=[viewer])
    def list_incidents(status: str | None = None) -> list[IncidentResult]:
        return pipeline.list(status)

    @app.get("/incidents/{incident_id}", dependencies=[viewer])
    def get(incident_id: str) -> IncidentResult:
        return pipeline.get(incident_id)

    @app.post("/incidents/{incident_id}/decision")
    def decide(incident_id: str, body: DecisionRequest,
               caller: Caller | None = approver) -> IncidentResult:
        name = caller.name if caller else body.approver
        if not name:
            raise HTTPException(422, "A decision needs the approver's name.")
        return pipeline.decide(incident_id, body.approved, name)

    return app
