# ADR 001: Agent architecture

**Status:** Accepted, 2026-12-24. Not yet implemented (Phase 2).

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
