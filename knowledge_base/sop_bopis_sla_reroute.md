# SOP: BOPIS pickup SLA risk and reroute

Category: BOPIS_SLA_RISK

BOPIS (Buy Online, Pick Up In Store) orders must be staged for pickup within 2 hours.

## Symptoms

- A BOPIS order is not staged and is near or past its SLA due time.
- Store logs show `store.pick_short`: an associate could not find the item.

## Diagnostic steps

1. Read the order with `GET /oms/orders/{order_id}`. Note the store, lines and SLA due time.
2. Read the logs with `GET /oms/logs/{correlation_id}` to confirm the pick short.
3. Read stock at every location with `GET /oms/inventory/{sku}` and find a location whose ATP covers each line.

## Root causes

- Phantom inventory: the system shows stock the store does not have.
- Item misplaced on the floor or in the back room.
- Store staff did not start the pick.

## Resolution

1. If the pick short is confirmed and another location has enough ATP, propose a reroute and submit it with
   `POST /oms/orders/{order_id}/reroute` only after approval. Prefer another store. Rerouting to a
   distribution center (a location not starting with `STORE-`) changes the order to ship-to-home.
2. The rerouted order is `ALLOCATED`. Release it with `POST /oms/orders/{order_id}/retry-webhook` under the
   retry gates, then confirm `RELEASED` with `GET /oms/orders/{order_id}`.
3. Remove the missing stock at the original store so it cannot be promised again: propose a negative
   adjustment with `POST /oms/inventory/{sku}/adjust`, once for `on_hand` and once for `ecom_on_hand`,
   each only after approval.
4. Tell the customer how and when they will now receive the order. A person sends this message.
5. If no location has enough ATP, escalate.

## Escalation thresholds

- Any P1 incident.
- Confidence below 0.65.
- No location can fill every line.

## Policy rules

- Every reroute and every inventory adjustment needs human approval, at any confidence.
- A retry may run automatically only when confidence is 0.85 or higher and the incident is not P1.
- Do not cancel or refund the order; offer alternatives through a person.
