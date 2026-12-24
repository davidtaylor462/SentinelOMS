# Post-mortem: store could not find the item for a pickup order

Category: BOPIS_SLA_RISK

A fictional past incident, written for this demonstration.

## What happened

A pickup order passed its staging SLA after an associate logged a pick short.

## Cause

The store system showed one unit that was not on the floor.

## What fixed it

The order was rerouted with approval, released, and the store's stock record was corrected. A person told the customer.

## Lesson

Correct the store's stock after rerouting, or the missing unit is promised to the next customer.
