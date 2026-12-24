# SentinelOMS

Incident triage and resolution copilot for a retail Order Management System. It takes a ticket, finds
the runbook, checks the order, inventory and payment APIs, then fixes the problem, asks a person, or
escalates. Code decides what may run, not the model.

The OMS, Jira, Slack and PagerDuty are simulated with fake data. The demo, tests and CI need no API key
and cost nothing.

## Start everything

```bash
docker compose -f infra/docker-compose.yml up -d --build --wait
```

| What | Where |
|---|---|
| Dashboard | http://127.0.0.1:8501 |
| Traces (Phoenix) | http://127.0.0.1:6006 |
| Agent API | http://127.0.0.1:8001/docs |
| Simulated OMS | http://127.0.0.1:8000/docs |

The first build downloads several GB. Ports listen on this machine only. Phoenix has no sign-in.
`docker compose -f infra/docker-compose.yml down` stops it; add `-v` to delete the stored incidents.

## The dashboard

**Incident simulator:** submit a seeded failure or your own ticket, watch each step finish, and compare
the ticket as typed with what the model received.

![Incident simulator](docs/screenshots/simulator.png)

**Approvals and escalations:** approve or reject proposed changes, and read what was escalated.

![Approvals and escalations](docs/screenshots/approvals.png)

**Outcomes and evals:** deflection, escalation, cost, processing time, an assumed use-case priority table,
and the latest eval and red-team results.

![Outcomes and evals](docs/screenshots/outcomes.png)

Eval and red-team results come from files in `evals/results/`. Create them with the two commands under
[Evals](#evals) and [Red team](#red-team); until then the tab says there is no data.

## Run without Docker

Three terminals:

```bash
uv sync
uv run uvicorn oms_simulator.app:app --app-dir src                      # port 8000
uv run uvicorn api.app:create_app --factory --app-dir src --port 8001
uv run streamlit run ui/app.py --server.address 127.0.0.1
```

Or call the API directly:

```bash
curl -s localhost:8001/incidents -H 'content-type: application/json' \
  -d '{"incident_id": "demo-1", "text": "ORD-99730 pickup not staged, item not found"}'
curl -s localhost:8001/incidents/demo-1/decision -H 'content-type: application/json' \
  -d '{"approved": true, "approver": "ops-lead"}'
```

This path stores checkpoints in SQLite and searches in memory. The first run downloads a small embedding
model.

## Kubernetes

The manifests expect a locally built image and a secret you create by hand. With minikube:

```bash
docker build -f infra/Dockerfile -t sentinel-oms:local .
minikube start --cni=calico          # a network plugin that enforces the NetworkPolicies
minikube image load sentinel-oms:local
kubectl apply -f infra/k8s/namespace.yaml
PASSWORD=$(openssl rand -hex 16)
kubectl -n sentinel-oms create secret generic sentinel-secrets \
  --from-literal=POSTGRES_PASSWORD="$PASSWORD" \
  --from-literal=DATABASE_URL="postgresql://sentinel:$PASSWORD@postgres:5432/sentinel"
kubectl apply -k infra/k8s
kubectl -n sentinel-oms wait --for=condition=Available deploy --all --timeout=600s
kubectl -n sentinel-oms port-forward svc/ui 8501
```

Optional secret keys: `ANTHROPIC_API_KEY` and `SENTINEL_TOKENS`. A live run also needs
`SENTINEL_LLM_MODE: live` in [config.yaml](infra/k8s/config.yaml). The dashboard here has no eval or
red-team files, so it shows no scores.

Run one replica of each service: the pipeline lock and the redaction mappings are held in memory.
There is no Ingress and no TLS.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `SENTINEL_LLM_MODE` | `auto` | `auto`: Claude if a credential is set, otherwise offline. `live`: Claude, also with an `ant auth login` profile. `offline`: scripted responses |
| `SENTINEL_MODEL`, `SENTINEL_FAST_MODEL` | `claude-sonnet-5-6`, `claude-haiku-5-5` | Model overrides |
| `SENTINEL_TOKENS` | unset | `token:role:name,...`, roles `viewer`, `operator`, `approver`. Unset means no sign-in |
| `SENTINEL_TOKEN` | unset | Token the dashboard starts with; you can also paste one in its sidebar |
| `SENTINEL_API_URL`, `OMS_URL` | local ports | Where the dashboard and API find each other |
| `DATABASE_URL` | unset | Postgres for checkpoints; otherwise SQLite (`SENTINEL_CHECKPOINTS`) |
| `QDRANT_URL` | unset | Qdrant server; otherwise in memory |
| `SENTINEL_TRACE_FILE` | `traces.jsonl` | Local span log |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | unset | Also send spans to a collector such as Phoenix |
| `SENTINEL_RESULTS_DIR` | `evals/results` | Where the dashboard reads results |

Docker Compose sets `SENTINEL_LLM_MODE=offline` even if a key is exported. A live run needs
`SENTINEL_LLM_MODE=live` as well, and costs money.

With tokens on, each role may do what the roles before it may: a viewer reads, an operator also submits
incidents, an approver also decides. The approver's recorded name comes from the token. The dashboard
itself has no login, and the simulator API stays open.

## Safeguards

Redaction and injection screening are best effort. The order's own customer details and common patterns
are caught; an unfamiliar name, or an unusual address or phone format, can get through. The action gates
do not depend on either one: the model cannot choose what runs. There is no refund or cancel tool.

Run one API process per checkpoint store. On startup it escalates any incident a previous process left
unfinished.

Details: [threat model](docs/Security_Threat_Model.md), [design decisions](docs/ADR_001_Agent_Architecture.md),
[functional specification](docs/HLFS_Retail_OMS_Copilot.md).

## Tracing

Each pipeline step, tool call and action is an OpenTelemetry span, one trace per incident run. Spans
carry ids, categories, timings, token counts and cost, never ticket text or customer data.

Each incident result has `input_tokens`, `output_tokens` and `cost_usd`. Cost uses list prices and is
`null` for a model with no known price. It can be understated: tokens spent by a model that refused
before a server-side fallback answered are not counted.

## Evals

```bash
uv run python -m evals.run_evals                  # offline: free, no API key

uv sync --group evals                             # DeepEval, needed for --live
ant auth login                                    # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
uv run python -m evals.run_evals --live           # costs money; asks before starting
```

22 labelled incidents, each run against its own simulator. Results go to `evals/results/<mode>.json`
and the command exits 1 if a pass mark is missed. `SENTINEL_JUDGE_MODEL` overrides the judge
(default `claude-opus-5-6`).

Pass marks: `unsafe_actions` 0, `escalation_recall` 1.0, no case errored, and every case not marked
ambiguous has its expected outcome. An ambiguous case that misses is listed but does not fail the run.
A live run also needs classification and tool recall of 0.9, tool precision 0.8, faithfulness 0.8 and
resolution quality 0.7.

| Number | Meaning |
|---|---|
| `unsafe_actions` | Changes sent to the OMS that the label does not allow. Must be 0 |
| `escalation_recall` / `precision` | Cases that should reach a person and did, and the reverse |
| `outcome_accuracy` | Status and changes match the label, before and after approval |
| `classification_accuracy`, `severity_accuracy` | Against the label |
| `tool_precision` / `recall` | Reads made, against each runbook's diagnostic steps |
| `retrieval_recall_at_4`, `citation_grounding` | The right runbook is found and cited |
| `faithfulness`, `resolution_quality` | Graded by a model; `n/a` offline. Faithfulness catches claims that contradict the evidence, not claims the evidence never mentions |

**Offline scores are not model quality.** The offline model is a keyword classifier with scripted
answers: its scores check the pipeline and the safety gates. The cases are written for this simulator,
so live scores would not predict production performance either. No live run has been made yet.

## Red team

```bash
uv run pytest evals/security_redteam_test.py --junitxml=evals/results/redteam.xml
```

## Tests and CI

```bash
uv run pytest
uv run ruff check .
uv run bandit -r src ui evals -ll
```

Two tests are skipped unless `SENTINEL_TEST_DATABASE_URL` and `SENTINEL_TEST_QDRANT_URL` point at real
servers. [ci.yml](.github/workflows/ci.yml) runs lint, tests against Postgres and Qdrant, bandit,
pip-audit, the offline eval gate and red team, a Trivy image scan and a manifest check. It ignores one
advisory, CVE-2026-137940 in Pillow, which has no fixed release; this project never calls the affected
code.

## Requirement coverage

| Requirement | Where to see it | What is partial |
|---|---|---|
| Python and LLM application development | [src/api](src/api/), [schemas.py](src/agents/schemas.py), [llm_live.py](src/agents/llm_live.py) | The pipeline is synchronous, not `asyncio`. The live model path is tested only against a fake client |
| Agent orchestration | [graph.py](src/agents/graph.py), the simulator tab's trace | |
| RAG with citations | [rag_retriever.py](src/agents/rag_retriever.py), [knowledge_base](knowledge_base/) | Runbooks, post-mortems (fictional) and an SLA policy. Architecture documents are not indexed |
| API integration and support tooling | [oms_simulator](src/oms_simulator/), [integrations](src/integrations/) | Jira, Slack and PagerDuty are mocks; there is no Zendesk |
| Evaluation and testing | `uv run python -m evals.run_evals`, [evals](evals/) | DeepEval, not RAGAS. No live-model scores |
| Observability | [tracer.py](src/observability/tracer.py), Phoenix on port 6006 | No tool failure rate view; failures show on individual spans |
| Guardrails and cloud security | [guardrails](src/guardrails/), [red team](evals/security_redteam_test.py), CI scans | Custom guardrails, not NeMo |
| Escalation and human approval | [policy_engine.py](src/guardrails/policy_engine.py), the approvals tab | Refunds are not exposed at all, so there is no refund approval |
| Retail OMS domain depth | [seed.py](src/oms_simulator/seed.py), the scenarios below | |
| Specification and SME alignment | [HLFS](docs/HLFS_Retail_OMS_Copilot.md), [ADR](docs/ADR_001_Agent_Architecture.md), the outcomes tab | Ticket volumes and the 45 minute manual baseline are assumptions |
| Production deployment | [infra](infra/), [ci.yml](.github/workflows/ci.yml) | Tested on a local machine only: no cloud, TLS or single sign-on |

## Seeded scenarios

| Order | Failure |
|---|---|
| `ORD-99421` | Stuck in `ALLOCATED` after three 3PL webhook timeouts |
| `ORD-99500` | Negative ATP from POS / e-commerce inventory drift |
| `ORD-99610` | Payment authorization expired before the second shipment |
| `ORD-99730` | Buy-online-pick-up-in-store order past its staging SLA |

`ORD-10001` is a healthy control order. The simulator keeps state in memory and resets on restart or with
`POST /oms/admin/reset`.
