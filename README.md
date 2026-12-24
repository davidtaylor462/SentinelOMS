# SentinelOMS

Incident triage and resolution copilot for a retail Order Management System.

**Status:** Phase 1 of 4. The OMS is a simulator with fake data; there is no agent yet.

## Run

```bash
uv sync
uv run uvicorn oms_simulator.app:app --app-dir src --reload   # API docs at http://127.0.0.1:8000/docs
uv run pytest
```

## Seeded scenarios

| Order | Failure |
|---|---|
| `ORD-99421` | Stuck in `ALLOCATED` after three 3PL webhook timeouts |
| `ORD-99500` | Negative ATP from POS / e-commerce inventory drift |
| `ORD-99610` | Payment authorization expired before the second shipment |
| `ORD-99730` | Buy-online-pick-up-in-store order past its staging SLA |

`ORD-10001` is a healthy control order. State is in memory and resets on restart or with
`POST /oms/admin/reset`.
