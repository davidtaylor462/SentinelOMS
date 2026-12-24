# SentinelOMS design

Approved 2026-12-24.

## Intent

An agent that takes a retail order incident, finds the matching runbook, checks the
order, inventory and payment APIs, then fixes it, asks a human, or escalates.

Purpose (working assumption, not contradicted at approval): a portfolio project that
shows hiring reviewers the skills in a target job description. The blueprint's
requirement coverage matrix stands in for that description.

## Goals

- Cover every row of the blueprint's coverage matrix with something that runs.
- A reviewer can run the demo and the tests with no API key and no cost.
- Claims are honest: simulated parts and estimated numbers are labelled as such.

## Non-goals

- Connecting to a real OMS, Jira, Slack or PagerDuty. These are simulated or mocked.
- Letting the agent refund or cancel orders, under any confidence or approval path.

## Approaches

1. **Real Claude plus an offline mode (chosen).** Scripted model responses when no key
   is set. More code, but the demo, tests and CI run free.
2. **Real Claude only.** Less code, but nothing runs without a paid key, CI included.

## Decisions

- **Model access:** one interface with a live implementation and an offline one. Eval
  scores count only from live runs; offline results are labelled "offline".
- **Models:** configurable. Default `claude-sonnet-5-6`, with `claude-haiku-5-5` for
  cheap steps such as classification.
- **Safety:** code decides what may run, not the model. Refund and cancel are not
  exposed to the agent. Confidence comes from checks on the gathered evidence, not only
  the model's self-rating.
- **Action gates:**

  | Condition | Action |
  |---|---|
  | P1 outage, or confidence < 0.65 | Escalate |
  | Inventory mutation or reroute | Human approval |
  | Safe retry, 0.65 <= confidence < 0.85 | Human approval |
  | Safe retry, confidence >= 0.85 | Run automatically, with audit log |

  Rows are checked top to bottom; the first match wins.
- **Classification:** the stuck-order scenario is labelled `ORDER_STUCK`; the 3PL
  webhook timeout is its root cause, not its category.
- **ROI metrics:** MTTR and time-saved figures are estimates, shown with their
  assumptions.
- **Local first:** SQLite and in-memory search by default. Docker Compose adds
  Postgres, Qdrant and Phoenix.
- **Stack:** Python 3.11+, uv, FastAPI, Pydantic v2, LangGraph, Streamlit, pytest.
- **Git:** work stays on `main`. Commits and pushes are done by hand by the owner.

## Phases

Each phase is planned, built and tested before the next starts.

1. Specs (HLFS, ADR), OMS simulator, four SOP runbooks, simulator tests.
2. Guardrails, hybrid retrieval, LangGraph pipeline, mocked integrations.
3. Tracing, golden dataset, evals, red-team tests.
4. Streamlit dashboard, Docker, Kubernetes manifests, CI.

The repository layout follows section 5 of the blueprint.

## Left to the builder

Internal module boundaries, data model details, seed data values, and library choices
not listed above.
