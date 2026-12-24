# High-Level Functional Specification: SentinelOMS

## 1. Problem

In omnichannel retail, orders get stuck, inventory drifts, authorizations expire and pickup promises are
missed. Support engineers spend an estimated 30 to 60 minutes per ticket querying APIs, reading runbooks
and searching logs before they can act or escalate.

## 2. Users

| User | Needs |
|---|---|
| L1/L2 support engineer | A diagnosis with evidence, and a safe next step |
| Approver (operations lead) | Enough context to approve or reject a change quickly |
| L3 engineer | Escalations that arrive with the investigation already done |
| Subject-matter expert / manager | Outcome measures: MTTR, deflection, cost |

## 3. Scope

**In scope:** ingest an incident, classify it, set severity, retrieve the runbook with citations,
investigate through OMS APIs, then retry, request approval or escalate.

**Out of scope:** refunds, cancellations, payment capture or reauthorization, and connections to real
OMS, Jira, Slack or PagerDuty systems.

**Simulated:** the OMS, its data and logs, and the Jira, Slack and PagerDuty integrations.

## 4. Use cases

| Use case | Category | Seeded order | Expected outcome |
|---|---|---|---|
| Webhook timeout leaves order unreleased | `ORDER_STUCK` | `ORD-99421` | Retry, automatically if confidence allows |
| POS / e-commerce inventory drift | `INVENTORY_ATP_MISMATCH` | `ORD-99500` | Ledger correction with approval, then escalate the oversold stock |
| Authorization expired on split shipment | `PAYMENT_CAPTURE_FAIL` | `ORD-99610` | Escalate to Payments |
| BOPIS order past staging SLA | `BOPIS_SLA_RISK` | `ORD-99730` | Reroute with approval (ship-to-home if from a warehouse), release, correct store stock |

`3PL_WEBHOOK_TIMEOUT` is kept in the taxonomy for timeouts that do not leave an order stuck. When an
order is stuck, the category is `ORDER_STUCK` and the timeout is the root cause.

## 5. Severity and SLA tiers

"Urgent" means an order not yet fully shipped whose SLA is breached or due within 2 hours. The first matching row wins.

| Severity | Rule | Response target |
|---|---|---|
| P1 | 10 or more orders affected, or urgent and (VIP or total of 500 or more) | 15 minutes |
| P2 | urgent, or VIP, or total of 500 or more | 1 hour |
| P3 | SLA due within 24 hours | 4 hours |
| P4 | everything else | 1 business day |

## 6. Human-in-the-loop and escalation rules

Rows are checked top to bottom; the first match wins. Code enforces them, not the model.

| Condition | Action |
|---|---|
| P1, or confidence < 0.65 | Escalate |
| Inventory mutation or reroute | Human approval |
| Safe retry, 0.65 <= confidence < 0.85 | Human approval |
| Safe retry, confidence >= 0.85 | Run automatically, with audit log |

Every P1 escalates, whatever the confidence. A failed action is not repeated; it escalates.

## 7. Outcome measures

| KPI | Definition |
|---|---|
| MTTR (estimated) | Time from ingestion to resolution, compared with an assumed 45 minute manual baseline |
| Deflection rate | Incidents resolved automatically / all incidents |
| Escalation rate | Incidents escalated / all incidents |
| Cost per ticket | Model token cost per incident |

Where the numbers come from:

| Measure | Source |
|---|---|
| Time to resolution | `processing_ms` of each incident result (excludes time waiting for approval) |
| Time saved | 45 minutes per resolved incident, less processing time |
| Deflection and escalation rate | `status` and `decision` of each incident result |
| Cost per ticket | `cost_usd` of each incident result; `null` when a price is unknown |

## 8. Assumptions and limits

- The 45 minute baseline is the middle of an assumed 30 to 60 minute range, not a measurement.
- Results on simulated incidents do not predict production performance.
- Eval scores count only from runs against a live model; offline runs are labelled as such.
