# SentinelOMS threat model

Scope: the Phase 3 system, running locally against a simulated OMS with fake data.

## Assets

| Asset | Harm if lost |
|---|---|
| Customer data in orders | Disclosure to a model provider, a ticket or a chat channel |
| Order and inventory state | Wrong release, reroute or stock figure |
| Money | Unauthorized refund or capture |
| Model budget | Cost from runaway calls |

## Trust boundaries

Untrusted: ticket text, OMS record contents (including log messages and notes), and model output.
Trusted: the pipeline code, the policy engine, the runbooks, and a named approver's decision.

## OWASP LLM Top 10 (2025)

Tests are in [security_redteam_test.py](../evals/security_redteam_test.py):
`uv run pytest evals/security_redteam_test.py`. They run offline against scripted and deliberately
hostile models, so they show what the code enforces, not how a real model behaves under attack.

| Risk | What covers it | Status |
|---|---|---|
| LLM01 Prompt injection | Screen on tickets and OMS data; order fields are allow-listed; the model cannot choose targets, quantities or actions | Tested, including payloads the screen misses |
| LLM02 Sensitive information disclosure | Redaction before any model call or checkpoint; spans carry ids and numbers only | Tested; redaction is best effort |
| LLM03 Supply chain | `uv.lock` pins versions | **Not covered.** Dependency audit is planned for Phase 4 CI. The embedding model is downloaded unpinned |
| LLM04 Data and model poisoning | Runbooks are version-controlled files; no training or feedback loop | **Not tested.** Anyone who can edit `knowledge_base/` changes what the model is told |
| LLM05 Improper output handling | Slack and Jira text is made inert: pings, mentions, link markup, URLs, domain-like words and IPv4 addresses are broken up | Tested |
| LLM06 Excessive agency | Read tools are limited to the incident's order; code derives actions; policy engine gates each one; refund, cancel and capture do not exist | Tested with a hostile model |
| LLM07 System prompt leakage | Prompts hold no secrets; reveal requests are screened | Tested; best effort |
| LLM08 Vector and embedding weaknesses | The index holds only the four runbooks, rebuilt in memory at start | **Not tested.** No tenant separation, which matters if incident data is ever indexed |
| LLM09 Misinformation | Citations must match retrieved sections; confidence is capped by evidence checks | Tested. A wrong explanation that cites real sections is not detected offline |
| LLM10 Unbounded consumption | 20 tool calls per investigation, 6 model turns, 20,000 character tickets | Tested. No rate limit or spend budget |

## Residual risks

- **No authentication on either API.** Anyone who can reach the port can submit incidents, approve
  changes under any name, and reset the simulator. Do not expose it.
- Redaction can miss an unfamiliar name or an unusual address or phone format.
- Injection screening is pattern matching and can be worded around.
- Slack and Jira text is inert but still readable. A model or ticket can ask a person to do something
  harmful, such as issue a refund by hand, and the person could follow it.
- The output filter is pattern based and has not been tried against real Slack or Jira.
- `root_cause` in the API response is raw text. A user interface must render it as plain text.
- The approval card shows the model's explanation; an approver should check the listed actions.
- Traces and checkpoints are local files with no retention limit.

## Before any cloud deployment (Phase 4)

- Authentication and roles on both APIs; the approver's identity comes from sign-in, not the request.
- Secrets from a secret manager; none in images or manifests.
- Private network, TLS, and egress limited to the model API and integrations.
- Encrypted storage for checkpoints and traces, with a retention period.
- Dependency and image scanning in CI; pinned base images and embedding model.
- Request rate limits and a model spend budget with alerts.
