# SOP: Inventory ATP drift between POS and e-commerce

Category: INVENTORY_ATP_MISMATCH

## Symptoms

- Available-to-Promise (on hand minus reserved) is negative.
- POS and e-commerce ledgers show different on-hand quantities.
- Orders accepted for stock that stores or warehouses cannot find.

## Diagnostic steps

1. Take the order ID from the ticket and read it with `GET /oms/orders/{order_id}`. There is no search by
   SKU; if the ticket names no order, a person must identify the affected orders.
2. Read every position for the SKU with `GET /oms/inventory/{sku}`. Compare `pos_on_hand`, `ecom_on_hand`,
   `on_hand`, `reserved` and `last_synced_at`.
3. Read the order's logs with `GET /oms/logs/{correlation_id}` and look for `pos.sync_failed`.

## Root causes

- POS sale events not applied to the e-commerce ledger after a sync failure.
- Late or duplicated sync messages.
- A physical count that differs from both ledgers (shrinkage or mis-picks).

## Resolution

1. Establish the true on-hand quantity. The POS ledger is the starting point; a physical count overrides it.
2. Correct each ledger that differs from the true quantity, with a delta of (true quantity - ledger value),
   using `POST /oms/inventory/{sku}/adjust` only after approval. Set `ledger` to `ecom_on_hand` for the
   e-commerce ledger or `on_hand` for the order system (the default). State the reason and the evidence.
3. Read the position again and check ATP. A negative ATP after correction means the stock is genuinely
   oversold: escalate so a person can reallocate orders or contact customers.

## Escalation thresholds

- Any P1 incident.
- Confidence below 0.65.
- ATP still negative after correction.
- The same SKU drifting at more than one location, which points to a sync outage.

## Policy rules

- Every inventory adjustment needs human approval, at any confidence.
- Never adjust stock only to make ATP non-negative; the number must match a real count or ledger.
- Never cancel an order to release stock.
