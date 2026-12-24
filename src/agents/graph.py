"""The incident pipeline: a redaction gateway, then a LangGraph that can pause for approval."""

import json
import re
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import asdict
from datetime import datetime, timezone

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

from guardrails.injection_detector import detect_injection
from guardrails.pii_scrubber import Scrubber
from guardrails.policy_engine import ESCALATE_BELOW, PolicyViolation, authorize, decide

from . import resolver
from .classifier import severity
from .evidence import Assessment, assess
from .investigator import investigate
from .llm import ModelClient, ModelError
from .oms_client import OmsCallError, OmsClient
from .rag_retriever import Chunk, HybridRetriever
from .schemas import Action, ActionType, Category, Decision, Incident, Severity
from .state import IncidentResult, State
from .tools import ReadTools, project_order

_ORDER_ID = re.compile(r"\bORD-\d+\b", re.I)
# "ORD-99421/99730": read from the raw text, because redaction can take the number for a phone.
_LISTED_ID = re.compile(r"\bORD-\d+\s*(?:/|&|\+|,|and\b)\s*#?(\d{4,})\b", re.I)
# Order numbers written some other way: "ORD 99730", "#99730" or a bare five-digit number.
_LOOSE_ID = re.compile(r"\bORD[\s#]*(\d+)\b|#\s?(\d{4,})\b|(?<![\w.$,-])(\d{5})(?![\w-]|\.\d)", re.I)
_NO_RUNBOOK = {Category.UNKNOWN, Category.WEBHOOK_TIMEOUT}


class UnknownIncident(Exception):
    pass


class NotAwaitingApproval(Exception):
    pass


class DuplicateIncident(Exception):
    pass


def _step(node: str, detail: str) -> list[dict]:
    return [{"node": node, "detail": detail}]


class Pipeline:
    def __init__(self, oms: OmsClient, model: ModelClient, retriever: HybridRetriever, *, jira, slack,
                 pagerduty, checkpoint_path: str,
                 clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)):
        self.oms, self.model, self.retriever = oms, model, retriever
        self.jira, self.slack, self.pagerduty = jira, slack, pagerduty
        self.clock = clock
        self._lock = threading.Lock()
        self._scrubbers: dict[str, Scrubber] = {}  # token mappings stay in memory only
        connection = sqlite3.connect(checkpoint_path, check_same_thread=False)
        self.graph = self._build().compile(checkpointer=SqliteSaver(connection))
        self._recover()

    # Public operations

    def submit(self, incident: Incident) -> IncidentResult:
        with self._lock:
            config = self._config(incident.incident_id)
            if self.graph.get_state(config).values:
                raise DuplicateIncident(f"Incident {incident.incident_id} already exists.")
            try:
                state = self._gateway(incident)
            except Exception as error:  # nothing unscreened is kept, but a person still hears of it
                self._scrubbers[incident.incident_id] = Scrubber()
                state = self._new_state(incident, "", None, f"Intake failed: {type(error).__name__}.")
            self._run(state, config, incident.incident_id)
            return self._result(incident.incident_id)

    def decide(self, incident_id: str, approved: bool, approver: str) -> IncidentResult:
        if not approver.strip():
            raise ValueError("A decision needs the approver's name.")
        with self._lock:
            if not self._awaiting(incident_id):
                raise NotAwaitingApproval(f"Incident {incident_id} is not waiting for approval.")
            answer = {"approved": approved, "approver": approver.strip()}
            self._run(Command(resume=answer), self._config(incident_id), incident_id)
            return self._result(incident_id)

    def get(self, incident_id: str) -> IncidentResult:
        with self._lock:
            return self._result(incident_id)

    # Gateway: everything here happens before anything is checkpointed

    def _gateway(self, incident: Incident) -> State:
        found = sorted({m.upper() for m in _ORDER_ID.findall(incident.text)})
        ids = sorted(set(found) | ({incident.order_id} if incident.order_id else set()))
        scrubber = Scrubber()
        orders, problems = {}, []
        for order_id in ids:
            try:
                order = self.oms.order(order_id)
                scrubber.register_customer(order["customer"])
                orders[order_id] = project_order(order)
            except OmsCallError as error:
                problems.append(f"Could not read {order_id}: {error.code}.")

        rules = detect_injection(incident.text)
        text = scrubber.redact(incident.text)
        numbers = {i.removeprefix("ORD-") for i in ids}
        others = {n for match in _LOOSE_ID.findall(_ORDER_ID.sub(" ", text)) for n in match if n} - numbers
        others |= set(_LISTED_ID.findall(incident.text)) - numbers
        order = orders.get(ids[0]) if len(ids) == 1 else None
        reason = None
        if rules:
            reason = f"Possible prompt injection ({', '.join(rules)})."
        elif len(ids) != 1:
            reason = f"Expected one order ID, found {len(ids)}."
        elif others:
            reason = f"The ticket may also refer to order {', '.join(sorted(others))}."
        elif order is None:
            reason = " ".join(problems)

        self._scrubbers[incident.incident_id] = scrubber
        return self._new_state(incident, text, order, reason)

    def _new_state(self, incident: Incident, text: str, order: dict | None, reason: str | None) -> State:
        return {"incident_id": incident.incident_id, "text": text, "mode": self.model.mode,
                "order_id": order["order_id"] if order else None, "order": order,
                "affected_orders": incident.affected_orders, "gate_reason": reason,
                "category": Category.UNKNOWN.value, "confidence": 0.0, "decision": Decision.ESCALATE.value,
                "root_cause": "", "citations": [], "executed": [], "in_flight": None, "approver": None,
                "trace": []}

    # Nodes

    def _classify(self, state: State) -> dict:
        level = severity(state["order"], state["affected_orders"], self.clock())
        update = {"severity": level.value}
        if state["gate_reason"]:
            return update | {"trace": _step("classify", f"skipped: {state['gate_reason']}")}
        try:
            result, _ = self.model.classify(state["text"])
        except ModelError as error:
            return update | {"gate_reason": str(error), "trace": _step("classify", "model failed")}
        if result.category in _NO_RUNBOOK:
            update["gate_reason"] = f"No runbook handles {result.category.value}."
        return update | {"category": result.category.value,
                         "trace": _step("classify", f"{result.category.value}, {level.value}")}

    def _retrieve(self, state: State) -> dict:
        chunks = self.retriever.search(state["text"], k=6, category=Category(state["category"]))
        return {"chunks": [asdict(c) for c in chunks],
                "trace": _step("retrieve", ", ".join(c.id for c in chunks))}

    def _investigate(self, state: State) -> dict:
        order, category = state["order"], Category(state["category"])
        tools = ReadTools(self.oms, self._scrubbers[state["incident_id"]], order)
        chunks = [Chunk(**c) for c in state["chunks"]]
        try:
            text, _ = investigate(self.model, category, order, chunks, state["text"], tools)
        except ModelError as error:
            return {"gate_reason": str(error), "trace": _step("investigate", "model failed")}
        reads = [{"tool": r["tool"], "args": r["args"]} for r in tools.records]
        detail = _step("investigate", ", ".join(r["tool"] for r in reads) or "no reads")
        if tools.unreachable:
            return {"gate_reason": "OMS UNREACHABLE during investigation.", "trace": detail}
        if tools.flags:
            return {"gate_reason": f"Possible prompt injection in OMS data ({', '.join(tools.flags)}).",
                    "trace": detail}
        assessment = assess(category, order, tools.records, self.clock())
        evidence = json.dumps(tools.shown)
        checks = "\n".join(f"- {c.name}: {'passed' if c.passed else 'failed'}" for c in assessment.checks)
        return {"reads": reads, "assessment": assessment.model_dump(mode="json"), "trace": detail,
                "briefing": f"{text}\n\n<tool_data>\n{evidence}\n</tool_data>\n\nChecks:\n{checks}"}

    def _resolve(self, state: State) -> dict:
        try:
            proposal, _ = self.model.resolve(state["briefing"])
        except ModelError as error:
            return {"gate_reason": str(error), "trace": _step("resolve", "model failed")}
        assessment = Assessment.model_validate(state["assessment"])
        score = resolver.confidence(assessment, proposal)
        level = Severity(state["severity"])
        chunks = [Chunk(**c) for c in state["chunks"]]
        update = {"confidence": score, "rating": proposal.confidence, "root_cause": proposal.root_cause,
                  "citations": resolver.valid_citations(proposal, chunks)}
        decision = decide(level, score, assessment.actions)
        if not proposal.recommend_action:
            decision = Decision.ESCALATE
            update["gate_reason"] = "The model advised against acting."
        elif decision == Decision.ESCALATE:
            update["gate_reason"] = (
                "P1 incidents always go to a person." if level == Severity.P1
                else assessment.escalate_reason if not assessment.actions
                else f"Confidence {score:.2f} is below {ESCALATE_BELOW}.")
        return update | {"decision": decision.value,
                         "trace": _step("resolve", f"{decision.value} at confidence {score:.2f}")}

    def _notify(self, state: State) -> dict:
        card = {"type": "approval_request", "incident_id": state["incident_id"],
                "severity": state["severity"], "root_cause": state["root_cause"],
                "actions": state["assessment"]["actions"]}
        sent = self._attempt(self.slack.send, card)
        return {} if sent else {"trace": _step("notify", "Slack notice failed")}

    def _await_approval(self, state: State) -> dict:
        # This node reruns from the top on resume, so it does nothing before the interrupt.
        answer = interrupt({"incident_id": state["incident_id"]})
        if not answer["approved"]:
            return {"gate_reason": f"Remediation rejected by {answer['approver']}.",
                    "trace": _step("await_approval", "rejected")}
        return {"approver": answer["approver"],
                "trace": _step("await_approval", f"approved by {answer['approver']}")}

    def _verify(self, state: State) -> dict:
        """After approval, check the same decision would still be reached."""
        stale = {"gate_reason": "The evidence changed after approval was requested; nothing was run.",
                 "trace": _step("verify", "stale approval")}
        try:
            order = self.oms.order(state["order_id"])
        except OmsCallError:
            return stale
        order.pop("customer")
        order = project_order(order)
        level = severity(order, state["affected_orders"], self.clock())
        tools = ReadTools(self.oms, Scrubber(), order)
        for read in state["reads"]:
            tools.call(read["tool"], read["args"])
        approved = Assessment.model_validate(state["assessment"])
        current = assess(Category(state["category"]), order, tools.records, self.clock())
        score = min(current.evidence_score, state["rating"]) if current.required_passed else 0.0
        if level == Severity.P1:
            return {"severity": level.value, "trace": _step("verify", "now P1"),
                    "gate_reason": "The incident became P1 while waiting; nothing was run."}
        if (tools.flags or current.actions != approved.actions
                or current.escalate_after != approved.escalate_after
                or decide(level, score, current.actions) == Decision.ESCALATE):
            return stale
        return {"severity": level.value, "confidence": score}

    def _prepare(self, state: State) -> dict:
        # Saved before the call, so a crash still says which action may have happened.
        actions = state["assessment"]["actions"]
        return {"in_flight": actions[len(state["executed"])]}

    def _perform_next(self, state: State) -> dict:
        assessment = Assessment.model_validate(state["assessment"])
        action = Action.model_validate(state["in_flight"])
        executed, failure = list(state["executed"]), None
        try:
            authorize(action.type, severity=Severity(state["severity"]),
                      confidence=state["confidence"], approver=state["approver"])
            self._perform(action, f"incident {state['incident_id']}")
            executed.append(state["in_flight"])
        except PolicyViolation as error:
            failure = f"{action.type.value} failed: {error}"
        except OmsCallError as error:
            unknown = error.code in ("UNREACHABLE", "BAD_RESPONSE")
            failure = (f"{action.type.value} outcome unknown: {error}. Check the OMS before repeating it."
                       if unknown else f"{action.type.value} failed: {error}")
        update = {"executed": executed, "in_flight": None}
        if failure is None and len(executed) < len(assessment.actions):
            return update
        if failure is None and assessment.escalate_after:
            failure = assessment.escalate_reason
        update["trace"] = _step("execute", f"{len(executed)} action(s) run")
        return update | ({"gate_reason": failure} if failure else {"status": "RESOLVED"})

    def _escalate(self, state: State) -> dict:
        reason = state["gate_reason"] or "Escalated."
        summary = f"[{state.get('severity', 'P2')}] {state.get('category')} {state['order_id'] or ''}: {reason}"
        body = {"incident_id": state["incident_id"], "ticket_text": state["text"],
                "root_cause": state["root_cause"], "citations": state["citations"],
                "evidence": state.get("briefing", ""), "executed": state["executed"]}
        failed = []
        # Page first, and let no integration's outage stop the others.
        if state.get("severity") == Severity.P1:
            if not self._attempt(self.pagerduty.trigger, summary, Severity.P1.value):
                failed.append("PagerDuty")
        ticket = self._attempt(self.jira.create_ticket, summary, body) or None
        if ticket is None:
            failed.append("Jira")
        if not self._attempt(self.slack.send, {"type": "escalation", "ticket": ticket, "summary": summary}):
            failed.append("Slack")
        detail = ticket or "no ticket"
        if failed:
            detail += f"; failed: {', '.join(failed)}"
        return {"status": "ESCALATED", "escalation_reason": reason, "ticket": ticket,
                "trace": _step("escalate", detail)}

    # Helpers

    @staticmethod
    def _attempt(call, *args):
        """Run an integration call. False means it failed."""
        try:
            result = call(*args)
        except Exception:
            return False
        return True if result is None else result

    def _perform(self, action: Action, reason: str) -> None:
        if action.type == ActionType.RETRY_WEBHOOK:
            self.oms.retry_webhook(action.order_id)
        elif action.type == ActionType.REROUTE:
            self.oms.reroute(action.order_id, action.target_location_id, reason)
        else:
            self.oms.adjust(action.sku, action.location_id, action.delta, action.ledger, reason)

    def _recover(self) -> None:
        """Report incidents a previous process left unfinished. Nothing is run again."""
        threads = {c.config["configurable"]["thread_id"] for c in self.graph.checkpointer.list(None)}
        for incident_id in sorted(threads):
            config = self._config(incident_id)
            snapshot = self.graph.get_state(config)
            state = snapshot.values
            if state and "status" not in state and "await_approval" not in snapshot.next:
                self._abandon(state, config, "Processing was interrupted.")

    def _abandon(self, state: State, config: dict, reason: str) -> None:
        if state.get("in_flight"):
            reason += (f" {state['in_flight']['type']} may have run; "
                       "check the OMS before repeating it.")
        update = self._escalate(state | {"gate_reason": reason}) | {"gate_reason": reason, "in_flight": None}
        self.graph.update_state(config, update, as_node="escalate")

    def _build(self) -> StateGraph:
        def unless_gated(next_node):
            return lambda state: "escalate" if state["gate_reason"] else next_node

        def after_resolve(state):
            return {Decision.AUTO: "prepare", Decision.APPROVAL: "notify",
                    Decision.ESCALATE: "escalate"}[Decision(state["decision"])]

        def after_perform(state):
            if state["gate_reason"]:
                return "escalate"
            return END if state.get("status") else "prepare"

        graph = StateGraph(State)
        for name in ("classify", "retrieve", "investigate", "resolve", "notify", "await_approval",
                     "verify", "prepare", "escalate"):
            graph.add_node(name, getattr(self, f"_{name}"))
        graph.add_node("perform", self._perform_next)
        graph.add_edge(START, "classify")
        graph.add_conditional_edges("classify", unless_gated("retrieve"), ["retrieve", "escalate"])
        graph.add_edge("retrieve", "investigate")
        graph.add_conditional_edges("investigate", unless_gated("resolve"), ["resolve", "escalate"])
        graph.add_conditional_edges("resolve", after_resolve, ["prepare", "notify", "escalate"])
        graph.add_edge("notify", "await_approval")
        graph.add_conditional_edges("await_approval", unless_gated("verify"), ["verify", "escalate"])
        graph.add_conditional_edges("verify", unless_gated("prepare"), ["prepare", "escalate"])
        graph.add_edge("prepare", "perform")
        graph.add_conditional_edges("perform", after_perform, ["prepare", "escalate", END])
        graph.add_edge("escalate", END)
        return graph

    def _run(self, payload, config: dict, incident_id: str) -> None:
        try:
            # "sync" saves each step before the next starts, which recovery depends on.
            self.graph.invoke(payload, config | {"recursion_limit": 100}, durability="sync")
        except Exception as error:  # a crash must still reach a person
            state = self.graph.get_state(config).values
            if not state:
                raise
            self._abandon(state, config, f"Processing failed: {type(error).__name__}.")

    @staticmethod
    def _config(incident_id: str) -> dict:
        return {"configurable": {"thread_id": incident_id}}

    def _awaiting(self, incident_id: str) -> bool:
        snapshot = self.graph.get_state(self._config(incident_id))
        if not snapshot.values:
            raise UnknownIncident(f"No incident {incident_id}.")
        return "await_approval" in snapshot.next

    def _result(self, incident_id: str) -> IncidentResult:
        awaiting = self._awaiting(incident_id)
        state = self.graph.get_state(self._config(incident_id)).values
        status = "AWAITING_APPROVAL" if awaiting else state.get("status", "INCOMPLETE")
        return IncidentResult(
            incident_id=incident_id, status=status, mode=state["mode"],
            category=state["category"], severity=state.get("severity", "P2"),
            confidence=state["confidence"], decision=state["decision"], root_cause=state["root_cause"],
            citations=state["citations"], actions=state.get("assessment", {}).get("actions", []),
            executed=state["executed"], escalation_reason=state.get("escalation_reason"),
            ticket=state.get("ticket"), trace=state["trace"])
