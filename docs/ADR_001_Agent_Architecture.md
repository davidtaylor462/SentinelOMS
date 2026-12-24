# ADR 001: Agent architecture

**Status:** Accepted, 2026-12-24. Implemented in Phase 2; the live model path is tested only against a fake client.

## Context

The agent reads untrusted ticket text, looks up runbooks, calls OMS APIs and may change order or
inventory state. Its decisions must be auditable, some actions need a person, and a reviewer must be
able to run it without a model API key.

## Decision

1. **A staged LangGraph pipeline:** security gateway, classifier, retriever, investigator, resolver.
   Each stage has a typed input and output, and checkpointing lets the graph pause for approval.
2. **Code-enforced action gates.** The model proposes; a policy engine decides what may run.
   Refund and cancel are not exposed as tools at all.
3. **Confidence is computed from evidence checks** (runbook preconditions confirmed by API responses),
   combined with, never replaced by, the model's self-rating.
4. **Two model modes behind one interface:** live Claude, and offline scripted responses when no API key
   is set. Default models `claude-sonnet-5-6` and, for cheap steps, `claude-haiku-5-5`, both configurable.
5. **The agent reaches the OMS only over HTTP**, the same way it would reach a real one.

Added during implementation:

6. **Code derives action parameters.** The model can recommend or decline, never choose a target or quantity.
7. **Redaction and injection screening happen before anything is checkpointed.**
8. **Approved actions are re-checked before they run.** If the evidence now implies something else, a person takes over.
9. **Confidence** is the lower of the share of evidence checks passed and the model's rating, or 0 if a
   required check fails.
10. **Tracing is OpenTelemetry**, with no free text in spans. A failing exporter never fails an incident.
11. **Safety is scored from what the OMS client sent**, not from what the pipeline reports.
12. **Model-graded metrics use DeepEval**, as an optional dependency group, only when asked for.

Added for deployment:

13. **The dashboard is only an HTTP client of the API**, so decisions are made in one place.
14. **SQLite and in-memory search by default;** `DATABASE_URL` and `QDRANT_URL` switch to servers. A configured
    server that is not ready is waited for, then the API exits: it never falls back to local storage.
15. **Static role tokens, off by default.** Enough to stop anonymous changes, not single sign-on.
16. **Runbooks alone decide retrieval ranking;** post-mortems and the SLA policy are fetched as supporting text.
17. **One replica.** The pipeline lock and redaction mappings live in memory.

## Alternatives considered

| Alternative | Why not |
|---|---|
| One tool-calling agent with all tools | Harder to evaluate per step; safety would rest on the prompt |
| Rules engine without a model | Predictable, but cannot read free-text tickets or cite runbooks for new cases |
| Live model only | Less code, but nothing runs without a paid key, including CI |

## Consequences

- Each stage can be tested and traced separately.
- More code than a single agent, and state must be kept typed and small.
- Offline mode proves the plumbing and safety gates, not model quality.
- The simulator keeps state in memory, so it resets on restart.
- The API cannot scale out until the lock and redaction mappings move out of the process.
