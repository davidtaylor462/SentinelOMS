# SentinelOMS threat model

Scope: the Phase 4 system (API, dashboard, Docker Compose and local Kubernetes), running against a
simulated OMS with fake data. Nothing has been deployed to a cloud.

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
| LLM03 Supply chain | `uv.lock` pins versions; CI runs pip-audit and Trivy; CI actions and scanners are pinned by hash | Partial. CI has not yet run on GitHub. Base and service images are pinned by tag, and the embedding model is downloaded unpinned. CVE-2026-137940 (Pillow, no fix yet, affected code unused) is ignored |
| LLM04 Data and model poisoning | Runbooks, post-mortems and the SLA policy are version-controlled files; no training or feedback loop | **Not tested.** Anyone who can edit `knowledge_base/` changes what the model is told |
| LLM05 Improper output handling | Slack and Jira text is made inert: pings, mentions, link markup, URLs, domain-like words and IPv4 addresses are broken up | Tested |
| LLM06 Excessive agency | Read tools are limited to the incident's order; code derives actions; policy engine gates each one; refund, cancel and capture do not exist | Tested with a hostile model |
| LLM07 System prompt leakage | Prompts hold no secrets; reveal requests are screened | Tested; best effort |
| LLM08 Vector and embedding weaknesses | The index holds the four runbooks, the post-mortems and the SLA policy, rebuilt at start, in memory or on a Qdrant server | **Not tested.** No tenant separation, which matters if incident data is ever indexed |
| LLM09 Misinformation | Citations must match retrieved sections; confidence is capped by evidence checks | Tested. A wrong explanation that cites real sections is not detected offline |
| LLM10 Unbounded consumption | 20 tool calls per investigation, 6 model turns, 20,000 character tickets | Tested. No rate limit or spend budget |

## Residual risks

- **Sign-in is off unless `SENTINEL_TOKENS` is set.** Without it, anyone who can reach the port can submit
  incidents and approve changes under any name.
- Tokens are static shared secrets with no expiry or rate limit. There is no TLS.
- The dashboard has no login of its own. With tokens on, a user pastes theirs; if `SENTINEL_TOKEN` is set
  on the dashboard, everyone who opens it acts with that token.
- The simulator API has no authentication: anyone who can reach it can change or reset its data.
- **Phoenix has sign-in switched off** in Compose and Kubernetes. Anyone on the machine (Compose) or with
  port-forward access (Kubernetes) can read and delete traces. Spans carry no ticket or customer text.
- Docker Compose has a documented default Postgres password. The database is not published outside the
  Compose network.
- Qdrant has no API key; only the network keeps others out.
- Redaction can miss an unfamiliar name or an unusual address or phone format.
- Injection screening is pattern matching and can be worded around.
- Slack and Jira text is inert but still readable. A model or ticket can ask a person to do something
  harmful, such as issue a refund by hand, and the person could follow it.
- The output filter is pattern based and has not been tried against real Slack or Jira.
- `root_cause` in the API response is raw text. The dashboard renders it, and ticket and OMS text, as plain
  text; any other client must do the same.
- The approval card shows the model's explanation; an approver should check the listed actions.
- Traces and checkpoints (files or database) are unencrypted and have no retention limit.

## What Phase 4 added

- Optional role tokens; with them on, the approver's name comes from the token.
- The application image runs as a non-root user, as does every pod in Kubernetes. In Compose, the Qdrant,
  Phoenix and Postgres images keep their own default users.
- The build context is an allow-list, so `.git` stays out; `.env`, secrets files, databases and traces are
  also excluded inside the allowed folders.
- Kubernetes: restricted pod security, deny-by-default network policies, `ClusterIP` services, no Ingress,
  secrets created by hand. Only the API may reach the internet, on port 443.
- Published Compose ports listen on `127.0.0.1` only. Third-party telemetry is off.

## Before any cloud deployment

- Single sign-on in place of static tokens, on every service including the dashboard, simulator and Phoenix.
- TLS, and secrets from a secret manager.
- Egress limited to the model API and integrations by host, not just by port.
- Encrypted storage for checkpoints and traces, with a retention period.
- Base and service images pinned by digest; the embedding model pinned by revision.
- Request rate limits and a model spend budget with alerts.
