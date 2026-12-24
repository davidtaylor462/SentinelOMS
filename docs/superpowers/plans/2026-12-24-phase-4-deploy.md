# SentinelOMS Phase 4: Dashboard, Deployment and CI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A reviewer can start the whole system with one command, drive incidents and approvals in a browser, and see CI enforce tests, scans and eval gates.

**Architecture:** The Streamlit UI is only an HTTP client of the API, so the pipeline stays the one place where decisions are made. SQLite and in-memory search stay the default; environment variables switch to Postgres, a Qdrant server and Phoenix.

**Tech Stack:** Streamlit (optional `ui` group), `langgraph-checkpoint-postgres`, Docker, docker compose, Kubernetes (minikube for the local check), GitHub Actions, ruff, bandit, pip-audit, Trivy, kubeconform.

**Spec:** `docs/superpowers/specs/2026-12-24-sentineloms-design.md`

## Global Constraints

- **No `git commit`, `git push`, branch creation or switching.** One commit message at the end.
- The demo, tests and CI need no API key and cost nothing. CI never runs `--live`.
- No image, manifest or workflow contains a secret. `.git` and `.env` never enter a build context.
- Third-party telemetry is off (Streamlit, Qdrant, Phoenix, DeepEval).
- Ticket text, OMS data and model text are shown as plain text in the UI, never as Markdown or HTML.
- Estimated or assumed numbers are labelled where they are shown.
- A screen with no data says so; it never shows 0% or 100%.

## Decisions made in this plan (review these)

1. **UI talks HTTP only.** The API gains list, stream and escalation routes.
2. **Live trace is real streaming**, one line per finished step, not a replay.
3. **Escalations are read from saved incidents**, not the mock Jira/Slack memory, so they survive a restart.
4. **Role tokens (new, can be dropped).** `SENTINEL_TOKENS` maps tokens to `viewer`, `operator` or `approver` and a name; the approver's name then comes from the token. Off when unset. This closes the "no authentication" risk in the threat model and backs the RBAC claim.
5. **Post-mortems and an SLA document join the knowledge base (new).** The coverage matrix promises retrieval over them and only the four runbooks exist.
6. **One replica.** The pipeline lock and redaction mappings are in memory; the manifests say so.
7. **Published ports bind to 127.0.0.1**; Kubernetes services are `ClusterIP` with no Ingress.
8. **Local verification downloads several GB** (container images, a minikube cluster). CI itself cannot be verified until you push.

## Review Focus

- A ticket containing Markdown links or HTML must appear in the UI as literal characters (Task 3).
- API unreachable or slow: the UI shows a message, not a traceback, and does not submit twice (Task 3).
- Approving an incident someone already decided shows "no longer waiting" and runs nothing (Task 4).
- Postgres or Qdrant not ready at start: the API waits or exits clearly, never falls back to local storage silently (Task 6).
- A build from this checkout must not copy `.git`, `.env`, checkpoints or traces into the image (Task 7).

## File Structure

```text
src/api/{app,auth}.py         src/agents/{graph,state,rag_retriever}.py
ui/{app,client,metrics}.py    infra/{Dockerfile,docker-compose.yml,k8s/}
.dockerignore                 .github/workflows/ci.yml
knowledge_base/{sla_policy,postmortem_*}.md
tests/api/  tests/ui/  tests/agents/  tests/infra/
```

---

### Task 1: API for the UI

**Files:** Modify `src/agents/{graph,state}.py`, `src/api/app.py`; test `tests/api/test_ui_routes.py`.

**Interfaces — Produces:**
- `IncidentResult` gains `redacted_text: str`, `evidence: str` (the redacted tool data the model saw), `created_at: datetime`, `processing_ms: float` (excludes approval wait), `approver: str | None`.
- `Pipeline.submit(incident, on_step: Callable[[dict], None] | None = None)`; step = `{"node", "detail", "ms"}`.
- `Pipeline.list(status: str | None = None) -> list[IncidentResult]`, newest first.
- `POST /incidents/stream` (NDJSON: `{"step": …}` lines, then `{"result": …}` or `{"error": …}`), `GET /incidents?status=`, `GET /health`.

- [ ] Failing tests: steps arrive in node order and end with the result; an approval incident ends the stream `AWAITING_APPROVAL`; duplicate id yields one `error` line; a failing `on_step` does not fail the incident; `list` filters by status; no customer data in `redacted_text`, `evidence` or any step.
- [ ] Run, expect failure. Implement. Run `uv run pytest -q`, expect pass.

### Task 2: Role tokens

**Files:** Create `src/api/auth.py`; modify `src/api/app.py`; test `tests/api/test_auth.py`.

**Interfaces — Produces:** `SENTINEL_TOKENS="tok:role:name,…"`; `viewer` reads, `operator` also submits, `approver` also decides. Header `Authorization: Bearer <token>`. `/health` stays open.

- [ ] Failing tests: unset means open; missing or wrong token 401; viewer submit 403; operator decide 403; approver decision records the token's name and ignores the body's `approver`; malformed `SENTINEL_TOKENS` stops startup; tokens never appear in errors or spans. Compare tokens with `hmac.compare_digest`.
- [ ] Run, expect failure. Implement. Run, expect pass.

### Task 3: UI, simulator and trace tab

**Files:** Create `ui/{app,client}.py`; modify `pyproject.toml` (`ui` group); test `tests/ui/test_simulator_tab.py` (Streamlit `AppTest`, fake client).

**Interfaces — Consumes:** Task 1 routes, Task 2 header. **Produces:** `ui.client.Api(base_url, token, http=None)` with `submit_stream`, `incidents`, `decide`, `reset_simulator`; `ApiError(message)`. Env `SENTINEL_API_URL`, `OMS_URL`, `SENTINEL_TOKEN`.

Tab shows: the four scenarios plus free text and affected-order count; steps as they finish; ticket as typed beside the redacted copy; citations with runbook text; evidence; decision, confidence, actions.

- [ ] Failing tests: a hostile ticket `[x](http://evil) <img src=x>` appears only in `st.text`/`st.code` elements; API down shows one error and no exception; one click sends one submit; reset button calls the simulator.
- [ ] Run, expect failure. Implement. Run, expect pass.

### Task 4: UI, approval queue tab

**Files:** Modify `ui/app.py`; test `tests/ui/test_approval_tab.py`.

Lists `AWAITING_APPROVAL` incidents with actions, targets and amounts, explanation and checks; approve or reject with a name (read-only when the token names one). Below: escalations with reason, ticket and severity.

- [ ] Failing tests: empty queue says so; approve without a name is blocked; a 409 shows "no longer waiting"; model text is plain text; escalations list matches the API.
- [ ] Run, expect failure. Implement. Run, expect pass.

### Task 5: UI, outcomes and eval tab

**Files:** Create `ui/metrics.py`; modify `ui/app.py`; test `tests/ui/test_metrics.py`.

**Interfaces — Produces:** `outcomes(incidents) -> {total, auto_resolved, approved_resolved, escalated, waiting, deflection_rate, escalation_rate, cost_per_ticket, median_processing_s, estimated_minutes_saved}`; `load_eval(path)`, `load_redteam(junit_xml_path)`; all return `None` for no data.

Definitions follow HLFS section 7. MTTR saving = 45 minutes assumed baseline minus processing time, resolved incidents only, labelled "estimate". Offline cost is labelled "offline: no model cost". Includes a use-case priority table (volume and effort marked as assumptions). Scores come from `evals/results/offline.json` (and `live.json`) and `evals/results/redteam.xml`, each with its date; missing files show the command that creates them.

- [ ] Failing tests: empty list gives all `None`; deflection counts only unapproved resolutions; unknown cost makes `cost_per_ticket` `None`; missing or corrupt result files give `None`.
- [ ] Run, expect failure. Implement. Run, expect pass.

### Task 6: Postgres, Qdrant server and the larger knowledge base

**Files:** Modify `src/agents/{graph,rag_retriever}.py`, `src/api/app.py`, `pyproject.toml`; create `knowledge_base/sla_policy.md`, `postmortem_{webhook_outage,inventory_drift,auth_expiry,bopis_pick_short}.md`; test `tests/agents/test_backends.py`.

**Interfaces — Produces:** `Pipeline(..., checkpointer=None)` (else SQLite at `checkpoint_path`); `HybridRetriever(kb_dir, qdrant_url=None)`; env `DATABASE_URL`, `QDRANT_URL`.

Post-mortems are labelled fictional. SLA values copy HLFS section 5. Retrieval must still return the category's runbook `Resolution` section.

- [ ] Failing tests: each category retrieves its SOP and its post-mortem; offline eval gates still pass; the same pipeline tests pass on Postgres and Qdrant when `SENTINEL_TEST_DATABASE_URL` / `SENTINEL_TEST_QDRANT_URL` are set (skipped otherwise); an unreachable `DATABASE_URL` raises after bounded retries.
- [ ] Run, expect failure. Implement. Run locally against throwaway containers, expect pass with 0 skipped.

### Task 7: Image and compose

**Files:** Create `infra/Dockerfile`, `infra/docker-compose.yml`, `.dockerignore`; test `tests/infra/test_images.py`.

One multi-stage image for simulator, API and UI: non-root, `uv sync --frozen --no-group evals`, embedding model and spaCy model baked in so it runs without network. Compose: the three plus Postgres, Qdrant, Phoenix; pinned tags; health checks and `depends_on`; ports on 127.0.0.1; the database password from the environment with a documented local-only default.

- [ ] Failing tests (static): `.dockerignore` excludes `.git`, `.env*`, `.venv`, checkpoints, traces; Dockerfile ends as a non-root user; no `latest` tags; every published port starts `127.0.0.1:`.
- [ ] Implement. Verify: `docker compose -f infra/docker-compose.yml up -d --build --wait`; drive one approval incident through the UI in a browser; confirm spans in Phoenix, the incident in Postgres, and that the image holds no `/app/.git`. Then `down -v`.

### Task 8: Kubernetes manifests

**Files:** Create `infra/k8s/{namespace,config,oms,api,ui,postgres,qdrant,phoenix,network-policy,kustomization}.yaml`; test `tests/infra/test_k8s.py`.

- [ ] Failing tests: every workload has requests, limits, probes, `runAsNonRoot` where the image allows and `allowPrivilegeEscalation: false`; API `replicas: 1`, `Recreate`; secrets only by reference; no Ingress or `NodePort`.
- [ ] Implement. Verify: `minikube start`, load the image, create the secret, `kubectl apply -k infra/k8s`, wait for ready, run one incident through a port-forward, then `minikube delete`.

### Task 9: CI

**Files:** Create `.github/workflows/ci.yml`; modify `pyproject.toml` (ruff, bandit settings).

Jobs, all with `permissions: contents: read`: ruff; pytest with Postgres and Qdrant services; `bandit -r src ui evals -ll`; `pip-audit` on the exported lock; offline eval gate and red-team report as artifacts; image build and Trivy (fail on fixable HIGH/CRITICAL); kubeconform.

- [ ] Run every job's command locally, expect pass. A finding is fixed, or ignored by ID with a written reason.

### Task 10: Docs and final check

**Files:** Modify `README.md`, `docs/{ADR_001_Agent_Architecture,HLFS_Retail_OMS_Copilot,Security_Threat_Model}.md`.

README: one-command start, screenshots of the three tabs, mode and environment variables, and a coverage table mapping each matrix row to the file or command that shows it, naming what is partial (mock integrations; synchronous pipeline rather than asyncio; no live-model scores).

- [ ] Update docs. Run `uv run pytest -q` and `uv run python -m evals.run_evals`, expect pass.
