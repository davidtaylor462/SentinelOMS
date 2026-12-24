# Post-mortem: store sales missing from the online ledger

Category: INVENTORY_ATP_MISMATCH

A fictional past incident, written for this demonstration.

## What happened

The website kept selling a sneaker size the warehouse did not have, and ATP went negative.

## Cause

A batch of POS sale events failed to apply to the e-commerce ledger.

## What fixed it

The e-commerce ledger was corrected to the POS count with approval. Orders still short were reallocated by a person.

## Lesson

Read every location for the SKU before correcting one; drift in two places means the sync itself is down.
