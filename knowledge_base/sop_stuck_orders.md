# SOP: Orders stuck before warehouse release

Category: ORDER_STUCK

Covers orders held in `ALLOCATED` because the 3PL or warehouse never acknowledged the pick ticket,
including webhook timeouts.

## Symptoms

- Order stays in `ALLOCATED` for more than 30 minutes.
- Logs show `wms.pick_ticket_webhook` with HTTP 502, 503 or 504.
- The warehouse has no pick task for the order.

## Diagnostic steps

1. Read the order with `GET /oms/orders/{order_id}`. Note status, fulfillment node, correlation ID and SLA due time.
2. Read the logs with `GET /oms/logs/{correlation_id}`. Count failed webhook attempts and note the last status code.
3. Check the reservation with `GET /oms/inventory/{sku}` for the fulfillment node, for every order line.
4. Confirm no later log shows the ticket as accepted.

## Root causes

- Warehouse or 3PL endpoint timeout (HTTP 504): the most common cause, usually transient.
- Gateway outage (HTTP 502 or 503) affecting many orders at once.
- Reservation lost or stock short at the node: a retry will not help.

## Resolution

1. If the order is `ALLOCATED`, the reservation is held and ATP at the node is not negative, retry the
   webhook with `POST /oms/orders/{order_id}/retry-webhook`.
2. Read the order again and confirm the status is `RELEASED`.
3. If the retry fails, do not retry again. Escalate.

## Escalation thresholds

- Any P1 incident.
- Confidence below 0.65.
- A retry that fails.
- Ten or more orders affected by the same gateway or warehouse: treat as an outage.

## Policy rules

- A retry may run automatically only when confidence is 0.85 or higher and the incident is not P1.
- Confidence from 0.65 up to 0.85 needs human approval before the retry.
- Never cancel or refund the order to clear a stuck state.
