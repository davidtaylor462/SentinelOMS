# SentinelOMS

Incident triage and resolution copilot for a retail Order Management System.

**Status:** Phase 2 of 4. The OMS, Jira, Slack and PagerDuty are simulated with fake data.

## Run

```bash
uv sync
uv run uvicorn oms_simulator.app:app --app-dir src --reload   # API docs at http://127.0.0.1:8000/docs
uv run pytest
```

## Run the agent

With the simulator running, in a second terminal:

```bash
uv run uvicorn api.app:create_app --factory --app-dir src --port 8001
curl -s localhost:8001/incidents -H 'content-type: application/json' \
  -d '{"incident_id": "demo-1", "text": "ORD-99730 pickup not staged, item not found"}'
curl -s localhost:8001/incidents/demo-1/decision -H 'content-type: application/json' \
  -d '{"approved": true, "approver": "ops-lead"}'
```

The first run downloads a small embedding model. The API has no authentication.

### Model modes

| `SENTINEL_LLM_MODE` | Behaviour |
|---|---|
| `auto` (default) | Claude if `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN` is set, otherwise offline |
| `live` | Claude; also works with an `ant auth login` profile |
| `offline` | Scripted responses. Proves the plumbing and safety gates, not model quality |

`SENTINEL_MODEL` and `SENTINEL_FAST_MODEL` override the models.

### Limits of the safeguards

Redaction and injection screening are best effort. The order's own customer details and common patterns
are caught; an unfamiliar name, or an unusual address or phone format, can get through. The action gates
do not depend on either one: the model cannot choose what runs.

Run one API process per checkpoint file. On startup it escalates any incident a previous process left
unfinished.

## Seeded scenarios

| Order | Failure |
|---|---|
| `ORD-99421` | Stuck in `ALLOCATED` after three 3PL webhook timeouts |
| `ORD-99500` | Negative ATP from POS / e-commerce inventory drift |
| `ORD-99610` | Payment authorization expired before the second shipment |
| `ORD-99730` | Buy-online-pick-up-in-store order past its staging SLA |

`ORD-10001` is a healthy control order. State is in memory and resets on restart or with
`POST /oms/admin/reset`.
