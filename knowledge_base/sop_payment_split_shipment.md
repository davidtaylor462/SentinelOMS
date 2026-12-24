# SOP: Split-shipment payment capture failures

Category: PAYMENT_CAPTURE_FAIL

## Symptoms

- A split order is `PARTIALLY_SHIPPED` and the next shipment is held.
- A capture has status `FAILED`, typically with error `AUTH_EXPIRED`.
- The authorization expiry time is in the past.

## Diagnostic steps

1. Read the order with `GET /oms/orders/{order_id}`. List shipments, their status and amounts.
2. Read the payment ledger with `GET /oms/payments/{order_id}`. Compare captured amounts with the order total
   and check each authorization's `expires_at` and `status`.
3. Read the logs with `GET /oms/logs/{correlation_id}` for `capture.failed`.

## Root causes

- The authorization hold expired before the later shipment was ready.
- The issuer declined the later capture.

## Resolution

1. Do not attempt another capture. This system has no reauthorization action.
2. Escalate to the Payments team with the order ID, the uncaptured amount, the expired authorization ID
   and the pending shipment ID.
3. Payments obtains a new authorization before the shipment is released.

## Escalation thresholds

- Always escalate. There is no automated or approval-based fix.
- Treat as urgent when the pending shipment is within 2 hours of its SLA.

## Policy rules

- Never capture, refund or cancel from the agent.
- Never include full card details in a ticket; the last four digits are redacted before any model sees them.
