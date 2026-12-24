# SentinelOMS Phase 1: Foundation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A tested OMS simulator with four seeded failures, four SOP runbooks, and the HLFS and ADR documents.

**Architecture:** A FastAPI app over an in-memory store that is re-seeded per app instance. Time is injected, so SLA breaches and expired authorizations are deterministic. Later phases talk to the simulator only over HTTP.

**Tech Stack:** Python 3.11+, uv, FastAPI, Pydantic v2, pytest, httpx.

**Spec:** `docs/superpowers/specs/2026-12-24-sentineloms-design.md`

## Global Constraints

- Python `>=3.11`; dependencies managed with uv.
- **No `git commit`, `git push`, branch creation or switching.** Each task ends by reporting a commit message for the owner to run.
- No refund or cancel endpoint exists anywhere in the simulator.
- All customer data is fake: `@example.com` emails, `555-01xx` phone numbers.
- No API key or network access is needed to run anything in this phase.

## Decisions made in this plan (review these)

- The simulator keeps state **in memory**, not SQLite. The blueprint allows either; nothing needs it to survive a restart.
- **Added** `POST /oms/inventory/{sku}/adjust`, which the blueprint does not list. Without it the inventory drift scenario has nothing for a human to approve.
- **No payment reauthorization endpoint.** The expired-authorization scenario always escalates.
- Severity values are new (Task 5). The blueprint names the inputs but no thresholds.

## Review Focus

- A retry sent twice must not release the order twice (Task 3).
- A reroute to a node without stock must fail and leave both inventories unchanged (Task 3).
- A reroute or retry on a shipped order must be refused (Task 3).
- An inventory adjustment that would make on-hand negative must be refused (Task 3).
- An unknown order, SKU, warehouse or correlation ID returns 404, not an empty success (Task 2).

## File Structure

```text
pyproject.toml
src/oms_simulator/__init__.py
src/oms_simulator/models.py     # Pydantic models and enums
src/oms_simulator/seed.py       # the scenarios, built relative to `now`
src/oms_simulator/store.py      # state and business rules
src/oms_simulator/app.py        # routes only
tests/oms_simulator/{test_seed,test_read_api,test_mutations}.py
tests/test_knowledge_base.py
knowledge_base/sop_{stuck_orders,inventory_atp_drift,payment_split_shipment,bopis_sla_reroute}.md
docs/HLFS_Retail_OMS_Copilot.md
docs/ADR_001_Agent_Architecture.md
```

---

### Task 1: Project setup, models and seeded store

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `src/oms_simulator/{__init__,models,seed,store}.py`
- Test: `tests/oms_simulator/test_seed.py`

**Interfaces:**
- Produces:
  - `OrderStatus`: `CREATED, AUTHORIZED, ALLOCATED, RELEASED, PARTIALLY_SHIPPED, SHIPPED`
  - `FulfillmentType`: `SHIP_TO_HOME, BOPIS, SPLIT_SHIPMENT`
  - `Order(order_id, status, fulfillment_type, fulfillment_node, correlation_id, total: Decimal, vip: bool, created_at, sla_due_at, customer: Customer, lines: list[OrderLine], shipments: list[Shipment])`
  - `Customer(name, email, phone, address)`; `OrderLine(sku, quantity)`; `Shipment(shipment_id, status, amount: Decimal)`
  - `InventoryPosition(sku, location_id, on_hand, reserved, pos_on_hand, ecom_on_hand, last_synced_at)` with computed `atp = on_hand - reserved`
  - `PaymentLedger(order_id, card_last4, authorizations: list[Authorization], captures: list[Capture])`; `Authorization(auth_id, amount, expires_at, status)`; `Capture(shipment_id, amount, status, error_code: str | None, at)`
  - `LogEntry(at, correlation_id, source, event, http_status: int | None, message)`
  - `Store(now: datetime | None = None)` with `.orders: dict[str, Order]`, `.inventory: dict[tuple[str, str], InventoryPosition]`, `.payments: dict[str, PaymentLedger]`, `.logs: dict[str, list[LogEntry]]`, `.now: datetime`, `.reset() -> None`

**Seed values** (times are relative to `now`):

| Order | Scenario | Facts |
|---|---|---|
| `ORD-10001` | healthy control | `SHIPPED`, `DC-01`, total 42.00, correlation `corr-10001` |
| `ORD-99421` | A: webhook timeout | `ALLOCATED`, `DC-02`, `SKU-TSHIRT-BLK-M` x2, total 84.00, SLA +6h, `corr-99421`; 3 `wms.pick_ticket_webhook` logs with 504; reservation still held |
| `ORD-99500` | B: ATP drift | `AUTHORIZED`, `DC-01`, `SKU-SNEAKER-42` x1, total 129.00, `corr-99500`; position on_hand 4, reserved 9, pos 4, ecom 12, synced -3h; logs show unapplied POS sales |
| `ORD-99610` | C: expired auth | `PARTIALLY_SHIPPED`, `SPLIT_SHIPMENT`, total 200.00, `corr-99610`; `SHP-99610-1` shipped and captured 120.00; `SHP-99610-2` pending 80.00; auth expired -1d; failed capture `AUTH_EXPIRED` |
| `ORD-99730` | D: BOPIS SLA | `RELEASED`, `BOPIS`, `STORE-104`, `SKU-HEADPHONES-01` x1, total 349.00, not VIP, created -150m, SLA -30m, `corr-99730`; log `store.pick_short`; `STORE-104` on_hand 1, reserved 1; `DC-01` on_hand 25, reserved 3 |

SLA for orders the table leaves out: `ORD-99500` +12h, `ORD-99610` +20h, `ORD-10001` -1d. Only `ORD-99730` is inside the 2 hour urgent window.

- [ ] **Step 1: Set up the project.** `uv init --bare`, then `uv add fastapi pydantic uvicorn` and `uv add --dev pytest httpx`. Set `requires-python = ">=3.11"` and pytest `pythonpath = ["src"]`. Ignore `.venv`, `__pycache__`, `.env`.

- [ ] **Step 2: Write the failing tests**

```python
NOW = datetime(2026, 1, 15, 12, 0, tzinfo=timezone.utc)

def test_seeds_five_orders():
    assert set(Store(NOW).orders) == {"ORD-10001", "ORD-99421", "ORD-99500", "ORD-99610", "ORD-99730"}

def test_drift_scenario_has_negative_atp():
    assert Store(NOW).inventory[("SKU-SNEAKER-42", "DC-01")].atp == -5

def test_bopis_order_is_past_sla():
    assert Store(NOW).orders["ORD-99730"].sla_due_at == NOW - timedelta(minutes=30)

def test_split_shipment_auth_is_expired():
    assert Store(NOW).payments["ORD-99610"].authorizations[0].expires_at < NOW

def test_webhook_timed_out_three_times():
    logs = Store(NOW).logs["corr-99421"]
    assert [e.http_status for e in logs if e.event == "wms.pick_ticket_webhook"] == [504, 504, 504]

def test_reset_restores_seed():
    s = Store(NOW)
    s.orders["ORD-99421"].status = OrderStatus.SHIPPED
    s.reset()
    assert s.orders["ORD-99421"].status == OrderStatus.ALLOCATED
```

- [ ] **Step 3: Run** `uv run pytest tests/oms_simulator/test_seed.py -v`. Expected: FAIL on import.
- [ ] **Step 4: Implement** the models, `seed.py` and `Store`. `now` defaults to the current UTC time.
- [ ] **Step 5: Run the same command.** Expected: 6 passed.
- [ ] **Step 6: Report commit message:** `Add OMS simulator models and seeded failure scenarios`

### Task 2: Read endpoints

**Files:**
- Create: `src/oms_simulator/app.py`
- Test: `tests/oms_simulator/test_read_api.py`

**Interfaces:**
- Consumes: `Store` and models from Task 1.
- Produces: `create_app(store: Store | None = None) -> FastAPI`, module-level `app = create_app()`, and:
  - `GET /health` -> `{"status": "ok"}`
  - `GET /oms/orders/{order_id}` -> `Order`
  - `GET /oms/inventory/{sku}?warehouse_id=` -> `list[InventoryPosition]`
  - `GET /oms/payments/{order_id}` -> `PaymentLedger`
  - `GET /oms/logs/{correlation_id}` -> `list[LogEntry]`

- [ ] **Step 1: Write the failing tests** (`client` fixture: `TestClient(create_app(Store(NOW)))`)

```python
def test_get_order(client):
    assert client.get("/oms/orders/ORD-99421").json()["status"] == "ALLOCATED"

def test_get_inventory_for_one_warehouse(client):
    body = client.get("/oms/inventory/SKU-SNEAKER-42", params={"warehouse_id": "DC-01"}).json()
    assert [p["atp"] for p in body] == [-5]

def test_get_payments_and_logs(client):
    assert client.get("/oms/payments/ORD-99610").json()["captures"][-1]["error_code"] == "AUTH_EXPIRED"
    assert len(client.get("/oms/logs/corr-99421").json()) >= 3

@pytest.mark.parametrize("path", [
    "/oms/orders/ORD-0", "/oms/inventory/NOPE", "/oms/payments/ORD-0",
    "/oms/logs/corr-0", "/oms/inventory/SKU-SNEAKER-42?warehouse_id=DC-99",
])
def test_unknown_ids_are_404(client, path):
    assert client.get(path).status_code == 404
```

- [ ] **Step 2: Run** `uv run pytest tests/oms_simulator/test_read_api.py -v`. Expected: FAIL on import.
- [ ] **Step 3: Implement** `create_app`. Every seeded order has a payment ledger.
- [ ] **Step 4: Run the same command.** Expected: all pass.
- [ ] **Step 5: Report commit message:** `Add OMS simulator read endpoints`

### Task 3: Mutation endpoints

**Files:**
- Modify: `src/oms_simulator/store.py`, `src/oms_simulator/app.py`, `README.md`
- Test: `tests/oms_simulator/test_mutations.py`

**Interfaces:**
- Produces:
  - `OmsError(code: str, status_code: int, message: str)`, returned as `{"code": ..., "message": ...}`
  - `Store.retry_webhook(order_id: str) -> Order`
  - `Store.reroute(order_id: str, target_location_id: str, reason: str) -> Order`
  - `Store.adjust_inventory(sku: str, location_id: str, delta: int, reason: str) -> InventoryPosition`
  - `POST /oms/orders/{order_id}/retry-webhook`
  - `POST /oms/orders/{order_id}/reroute` with `{"target_location_id", "reason"}`
  - `POST /oms/inventory/{sku}/adjust` with `{"location_id", "delta", "reason"}`
  - `POST /oms/admin/reset`

**Rules:**
- Retry: only from `ALLOCATED`, else 409 `INVALID_STATE`. Success sets `RELEASED` and appends a 200 log.
- Reroute: only from `ALLOCATED` or `RELEASED` (else 409 `INVALID_STATE`). Same node is 409 `SAME_NODE`. Target ATP below the line quantity is 409 `INSUFFICIENT_ATP`. All lines are checked before anything moves. Success moves the reservation, sets the node, sets `ALLOCATED`, appends a log.
- Adjust: `delta == 0` or a negative resulting on_hand is 422 `INVALID_ADJUSTMENT`. Success appends a log under `corr-adjust-{sku}`.

- [ ] **Step 1: Write the failing tests**

```python
def test_retry_releases_order_once(client):
    assert client.post("/oms/orders/ORD-99421/retry-webhook").json()["status"] == "RELEASED"
    again = client.post("/oms/orders/ORD-99421/retry-webhook")
    assert (again.status_code, again.json()["code"]) == (409, "INVALID_STATE")

def test_reroute_moves_reservation(client, store):
    r = client.post("/oms/orders/ORD-99730/reroute", json={"target_location_id": "DC-01", "reason": "pick short"})
    assert r.json()["fulfillment_node"] == "DC-01"
    assert store.inventory[("SKU-HEADPHONES-01", "DC-01")].reserved == 4
    assert store.inventory[("SKU-HEADPHONES-01", "STORE-104")].reserved == 0

def test_reroute_without_stock_changes_nothing(client, store):
    store.inventory[("SKU-HEADPHONES-01", "DC-01")].reserved = 25
    r = client.post("/oms/orders/ORD-99730/reroute", json={"target_location_id": "DC-01", "reason": "x"})
    assert r.json()["code"] == "INSUFFICIENT_ATP"
    assert store.orders["ORD-99730"].fulfillment_node == "STORE-104"
    assert store.inventory[("SKU-HEADPHONES-01", "STORE-104")].reserved == 1

def test_shipped_order_cannot_be_retried_or_rerouted(client):
    assert client.post("/oms/orders/ORD-10001/retry-webhook").status_code == 409
    r = client.post("/oms/orders/ORD-10001/reroute", json={"target_location_id": "DC-02", "reason": "x"})
    assert r.status_code == 409

def test_adjust_inventory(client):
    body = {"location_id": "DC-01", "delta": 5, "reason": "recount"}
    assert client.post("/oms/inventory/SKU-SNEAKER-42/adjust", json=body).json()["atp"] == 0

@pytest.mark.parametrize("delta", [0, -5])
def test_bad_adjustment_is_refused(client, delta):
    body = {"location_id": "DC-01", "delta": delta, "reason": "x"}
    assert client.post("/oms/inventory/SKU-SNEAKER-42/adjust", json=body).status_code == 422

def test_no_refund_or_cancel_routes(client):
    paths = " ".join(client.get("/openapi.json").json()["paths"])
    assert "refund" not in paths and "cancel" not in paths
```

- [ ] **Step 2: Run** `uv run pytest tests/oms_simulator/test_mutations.py -v`. Expected: FAIL with 404s.
- [ ] **Step 3: Implement** the three store methods, `OmsError`, its handler and the routes. Add run and test commands to the README: `uv run uvicorn oms_simulator.app:app --app-dir src --reload`.
- [ ] **Step 4: Run** `uv run pytest -v`. Expected: all pass.
- [ ] **Step 5: Report commit message:** `Add OMS simulator retry, reroute and inventory adjust endpoints`

### Task 4: SOP runbooks

**Files:**
- Create: the four `knowledge_base/sop_*.md`
- Test: `tests/test_knowledge_base.py`

**Interfaces:**
- Consumes: the routes from Tasks 2 and 3; the action gates table in the spec.
- Produces: each file has an H1, a `Category:` line, and the H2 sections `Symptoms`, `Diagnostic steps`, `Root causes`, `Resolution`, `Escalation thresholds`, `Policy rules`. Phase 2 cites by file and H2.

| File | Category | Resolution |
|---|---|---|
| `sop_stuck_orders.md` | `ORDER_STUCK` (covers 3PL webhook timeout) | check reservation, then retry webhook under the gates; escalate if it fails again |
| `sop_inventory_atp_drift.md` | `INVENTORY_ATP_MISMATCH` | compare POS and e-comm ledgers; adjustment needs human approval |
| `sop_payment_split_shipment.md` | `PAYMENT_CAPTURE_FAIL` | always escalate to Payments; never recapture, refund or cancel |
| `sop_bopis_sla_reroute.md` | `BOPIS_SLA_RISK` | confirm pick short and target stock; reroute needs human approval |

- [ ] **Step 1: Write the failing tests**

```python
FILES = sorted(Path("knowledge_base").glob("sop_*.md"))
SECTIONS = ["Symptoms", "Diagnostic steps", "Root causes", "Resolution", "Escalation thresholds", "Policy rules"]

def test_four_runbooks():
    assert len(FILES) == 4

@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_runbook_structure(path):
    text = path.read_text()
    assert re.findall(r"^## (.+)$", text, re.M) == SECTIONS
    assert re.search(r"^Category: [A-Z0-9_]+$", text, re.M)

@pytest.mark.parametrize("path", FILES, ids=lambda p: p.name)
def test_cited_endpoints_exist(path):
    routes = {(m.upper(), re.sub(r"\{[^}]+\}", "{}", p))
              for p, ops in create_app().openapi()["paths"].items() for m in ops}
    cited = re.findall(r"`(GET|POST) (/oms/[^`?\s]+)", path.read_text())
    assert cited
    for method, p in cited:
        assert (method, re.sub(r"\{[^}]+\}", "{}", p)) in routes
```

- [ ] **Step 2: Run** `uv run pytest tests/test_knowledge_base.py -v`. Expected: `test_four_runbooks` fails.
- [ ] **Step 3: Write the runbooks.** Cite endpoints as `` `GET /oms/orders/{order_id}` ``. State the gate thresholds 0.85 and 0.65 where they apply.
- [ ] **Step 4: Run the same command.** Expected: all pass.
- [ ] **Step 5: Report commit message:** `Add OMS SOP runbooks`

### Task 5: HLFS and ADR

**Files:**
- Create: `docs/HLFS_Retail_OMS_Copilot.md`, `docs/ADR_001_Agent_Architecture.md`

**Interfaces:**
- Produces: the severity rules and KPI definitions that Phases 2 and 4 implement.

**Severity** (first match wins; "urgent" means SLA breached or due within 2 hours):

| Severity | Rule | Response target |
|---|---|---|
| P1 | 10 or more orders affected, or urgent and (VIP or total >= 500) | 15 min |
| P2 | urgent, or VIP, or total >= 500 | 1 hour |
| P3 | SLA due within 24 hours | 4 hours |
| P4 | everything else | 1 business day |

Every P1 escalates, whatever the confidence.

**KPIs:** MTTR (estimated, against an assumed 45 minute manual baseline, the middle of the blueprint's 30 to 60); deflection rate (auto-resolved / all incidents); escalation rate; cost per ticket (model tokens).

- [ ] **Step 1: Write the HLFS:** problem, users, in and out of scope, the four use cases mapped to seeded order IDs, severity table, action gates (copied from the spec), KPIs, assumptions. Label what is simulated.
- [ ] **Step 2: Write the ADR:** status, context, decision (LangGraph staged pipeline; code-enforced gates; live and offline model modes), alternatives (single tool-calling agent; rules engine without a model; live-only), consequences.
- [ ] **Step 3: Verify.** `grep -nE "TBD|TODO" docs/*.md` prints nothing, and the gate thresholds match the spec.
- [ ] **Step 4: Report commit message:** `Add HLFS and agent architecture ADR`
