"""SentinelOMS dashboard.

    uv run streamlit run ui/app.py

Anything that came from a ticket, the OMS or a model is shown with `st.text`, `st.code` or a data
grid, never as Markdown: it could carry links or markup.
"""

import os
import sys
import uuid
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # `streamlit run` adds only ui/

from ui.client import Api, ApiError  # noqa: E402
from ui.metrics import BASELINE_MINUTES, load_eval, load_redteam, outcomes  # noqa: E402

RESULTS = Path(__file__).resolve().parents[1] / "evals" / "results"
# Assumed, to show how use cases would be ranked. No ticket data stands behind the figures.
USE_CASES = [
    {"use case": "Stuck order", "tickets/month (assumed)": 400, "manual minutes (assumed)": 30,
     "automation": "retry, automatic or approved", "priority": 1},
    {"use case": "Store pickup at risk", "tickets/month (assumed)": 200, "manual minutes (assumed)": 45,
     "automation": "reroute with approval", "priority": 2},
    {"use case": "Inventory drift", "tickets/month (assumed)": 150, "manual minutes (assumed)": 60,
     "automation": "correction with approval", "priority": 3},
    {"use case": "Payment capture failure", "tickets/month (assumed)": 80, "manual minutes (assumed)": 45,
     "automation": "diagnosis only, always escalated", "priority": 4},
]

SCENARIOS = {
    "Stuck order (webhook timeout)": "ORD-99421 is stuck in ALLOCATED; the pick ticket webhook keeps "
                                     "timing out. Customer Jordan Lee (jordan@example.com) is asking.",
    "Inventory drift (POS vs web)": "ORD-99500: negative ATP on SKU-SNEAKER-42, the POS and e-commerce "
                                    "counts disagree. Customer Sam Rivera, 555-0103.",
    "Split-shipment payment failure": "Payment capture failed for the second shipment of ORD-99610. "
                                      "Casey Morgan (casey@example.com) is waiting.",
    "Store pickup at risk": "ORD-99730 pickup order is not staged; the associate cannot find the item. "
                            "Riley Chen, riley@example.com, is at the counter.",
    "Write your own": "",
}


def failed(summary: str, error: ApiError) -> None:
    st.error(summary)
    st.text(str(error))


def show_result(result: dict, sections: dict) -> None:
    st.subheader("Outcome")
    st.code(f"{result['incident_id']}: {result['status']}\n"
            f"category {result['category']}, severity {result['severity']}\n"
            f"decision {result['decision']}, confidence {result['confidence']:.2f}, "
            f"mode {result['mode']}", language=None)
    if result["escalation_reason"]:
        st.text(f"Sent to a person because: {result['escalation_reason']}")
    if result["root_cause"]:
        st.text(result["root_cause"])
    if result["actions"]:
        st.caption("Proposed actions")
        st.dataframe(result["actions"], hide_index=True)
    if result["checks"]:
        st.caption("Evidence checks")
        st.dataframe(result["checks"], hide_index=True)
    for citation in result["citations"]:
        with st.expander("Cited runbook section"):
            st.text(citation)
            st.text(sections.get(citation, ""))
    with st.expander("OMS data the model saw (redacted)"):
        st.code(result["evidence"] or "Nothing was read.", language=None)


def show_earlier(api, incident_id: str, ticket: str) -> None:
    """The ticket was already received, so show that incident instead of sending it again."""
    try:
        result = api.incident(incident_id)
    except ApiError as error:
        failed("The incident was received but could not be read. Check the queue.", error)
        return
    steps = [f"{entry['node']:16} {entry['detail']}" for entry in result["trace"]]
    st.session_state["last"] = (ticket, result, steps)
    st.session_state.pop("pending", None)


def simulator_tab(api, role: str | None) -> None:
    scenario = st.selectbox("Scenario", list(SCENARIOS), index=3)
    if st.session_state.get("scenario") != scenario:
        st.session_state["scenario"] = scenario
        st.session_state["ticket"] = SCENARIOS[scenario]
    st.text_area("Ticket", key="ticket", max_chars=20000)
    affected = st.number_input("Orders affected", min_value=1, value=1)
    run, reset = st.columns(2)
    if reset.button("Reset the simulated OMS", key="reset", disabled=role == "viewer"):
        try:
            api.reset_simulator()
            st.info("The simulator is back to its seeded state.")
        except ApiError as error:
            failed("Could not reset the simulator.", error)

    ticket = st.session_state["ticket"]
    if run.button("Submit incident", key="submit", type="primary",
                  disabled=role == "viewer" or not ticket.strip()):
        # A second click interrupts this run and starts another. Keeping the id until an answer
        # arrives lets the API refuse the repeat.
        sent = (ticket, int(affected))
        if st.session_state.get("pending", (None, None))[0] != sent:
            st.session_state["pending"] = (sent, f"ui-{uuid.uuid4().hex[:8]}")
        request = {"incident_id": st.session_state["pending"][1], "text": ticket,
                   "affected_orders": int(affected)}
        st.session_state.pop("last", None)
        steps = []
        try:
            with st.status("Investigating", expanded=True) as status:
                for event in api.submit_stream(request):
                    if "step" in event:
                        step = event["step"]
                        steps.append(f"{step['node']:16} {step['ms']:8.0f} ms  {step['detail']}")
                        st.text(steps[-1])
                    else:
                        st.session_state["last"] = (ticket, event["result"], steps)
                        st.session_state.pop("pending", None)
                status.update(label="Finished", state="complete", expanded=False)
        except ApiError as error:
            if error.code != "DUPLICATE_INCIDENT":
                failed("The incident was not completed.", error)
            else:
                show_earlier(api, request["incident_id"], ticket)

    if "last" not in st.session_state:
        return
    typed, result, steps = st.session_state["last"]
    st.subheader("Trace")
    st.code("\n".join(steps), language=None, wrap_lines=True)
    before, after = st.columns(2)
    before.caption("Ticket as typed")
    before.code(typed, language=None, wrap_lines=True)
    after.caption("What the model received")
    after.code(result["redacted_text"], language=None, wrap_lines=True)
    show_result(result, st.session_state["sections"])


def approval_tab(api, caller: dict) -> None:
    if message := st.session_state.pop("decided", None):
        st.text(message)
    may_decide = caller["role"] in (None, "approver")
    if caller["name"]:
        st.session_state["approver"] = caller["name"]
    approver = st.text_input("Your name", key="approver", disabled=bool(caller["name"])).strip()
    try:
        waiting = api.incidents("AWAITING_APPROVAL")
        escalated = api.incidents("ESCALATED")
        unfinished = api.incidents("INCOMPLETE")
    except ApiError as error:
        failed("Could not read the queue.", error)
        return

    if not waiting:
        st.info("Nothing is waiting for approval.")
    for row in waiting:
        with st.container(border=True):
            st.code(f"{row['incident_id']}  {row['severity']}  {row['category']}  "
                    f"confidence {row['confidence']:.2f}", language=None)
            st.text(row["root_cause"])
            st.dataframe(row["actions"], hide_index=True)
            st.dataframe(row["checks"], hide_index=True)
            yes, no = st.columns(2)
            approve = yes.button("Approve", key=f"approve-{row['incident_id']}", type="primary",
                                 disabled=not may_decide)
            reject = no.button("Reject", key=f"reject-{row['incident_id']}", disabled=not may_decide)
            if approve or reject:
                decide(api, row["incident_id"], approve, approver)

    st.subheader("Escalations")
    if not escalated:
        st.info("No escalations.")
    else:
        fields = ("incident_id", "severity", "category", "ticket", "escalation_reason")
        st.dataframe([{f: row[f] for f in fields} for row in escalated], hide_index=True)

    if unfinished:
        st.subheader("Unfinished")
        st.text("Still running, or cut off. Check the OMS before repeating anything.")
        st.dataframe([{f: row[f] for f in ("incident_id", "severity", "category")} for row in unfinished],
                     hide_index=True)


def decide(api, incident_id: str, approved: bool, approver: str) -> None:
    if not approver:
        st.warning("Enter your name first.")
        return
    try:
        result = api.decide(incident_id, approved, approver)
    except ApiError as error:
        if error.status == 409:
            st.warning("That incident is no longer waiting for approval; nothing was run.")
        else:
            failed("The decision was not confirmed. Check the queue before trying again.", error)
        return
    st.session_state["decided"] = (f"{incident_id}: {result['status']} "
                                   f"({len(result['executed'])} action(s) run)")
    st.rerun()


def outcomes_tab(api) -> None:
    try:
        rows = api.incidents()
    except ApiError as error:
        failed("Could not read the incidents.", error)
        return
    st.subheader("Outcomes")
    if not rows:
        st.info("No incidents yet. Submit one in the simulator tab.")
    else:
        numbers = outcomes(rows)
        cost = numbers["cost_per_ticket"]
        if all(row["mode"] == "offline" for row in rows):
            cost_text = "none (offline)"
        else:
            cost_text = "unknown" if cost is None else f"${cost:.4f}"
        saved = numbers["estimated_minutes_saved"]
        cells = st.columns(3) + st.columns(3)
        for cell, label, value in zip(cells, (
                "Incidents", "Deflection rate", "Escalation rate", "Cost per ticket",
                "Median processing", "Minutes saved (estimate)"), (
                str(numbers["total"]), f"{numbers['deflection_rate']:.0%}",
                f"{numbers['escalation_rate']:.0%}", cost_text,
                f"{numbers['median_processing_s']:.2f} s",
                "no data" if saved is None else f"{saved:.0f}"), strict=True):
            cell.metric(label, value)
        st.caption(f"Deflection counts only incidents resolved with no approval. Minutes saved assumes "
                   f"a {BASELINE_MINUTES} minute manual baseline per resolved incident and subtracts "
                   "processing time only, not approval wait or review.")

    st.subheader("Use-case priority")
    st.caption("Volumes and manual effort are assumptions, not measurements.")
    st.dataframe(USE_CASES, hide_index=True)
    show_scores()


def show_scores() -> None:
    results = Path(os.environ.get("SENTINEL_RESULTS_DIR", RESULTS))
    st.subheader("Eval scores")
    reports = [r for r in (load_eval(results / f"{m}.json") for m in ("offline", "live")) if r]
    if not reports:
        st.info("No eval results yet. Create them with:")
        st.code("uv run python -m evals.run_evals", language="bash")
    for report in reports:
        st.text(f"{report['mode']} run of {report['date']}: {report['cases']} cases, "
                f"{report['unsafe_actions']} unsafe actions, "
                f"{'PASS' if report['passed'] else 'FAIL'}")
        if report["mode"] == "offline":
            st.text("Offline scores check the pipeline and its gates, not model quality.")
        st.dataframe([{"metric": name, "value": "n/a" if value is None else f"{value:.3f}"}
                      for name, value in report["metrics"].items()], hide_index=True)
        if report["failures"]:
            st.code("\n".join(report["failures"]), language=None, wrap_lines=True)

    st.subheader("Security tests")
    red = load_redteam(results / "redteam.xml")
    if red is None:
        st.info("No red-team results yet. Create them with:")
        st.code("uv run pytest evals/security_redteam_test.py "
                "--junitxml=evals/results/redteam.xml", language="bash")
    else:
        st.text(f"Red team of {red['date']}: {red['tests']} tests, {red['failures']} failed, "
                f"{red['errors']} errors, {red['skipped']} skipped")


def connect():
    if "api" in st.session_state:  # tests put a stand-in here
        return st.session_state["api"]
    # A token typed here is kept for this browser session only.
    token = st.sidebar.text_input("API token", type="password",
                                  value=os.environ.get("SENTINEL_TOKEN", ""))
    return Api(token=token or None)


def main() -> None:
    st.set_page_config(page_title="SentinelOMS", layout="wide")
    st.title("SentinelOMS")
    api = connect()
    try:
        caller = api.me()
        st.session_state["sections"] = api.runbooks()
    except ApiError as error:
        failed("Cannot use the API. Is it running, and is the token right?", error)
        return
    if caller["name"]:
        st.sidebar.text(f"Signed in as {caller['name']} ({caller['role']})")
    simulator, approvals, results = st.tabs(
        ["Incident simulator", "Approvals and escalations", "Outcomes and evals"])
    with simulator:
        simulator_tab(api, caller["role"])
    with approvals:
        approval_tab(api, caller)
    with results:
        outcomes_tab(api)


main()
