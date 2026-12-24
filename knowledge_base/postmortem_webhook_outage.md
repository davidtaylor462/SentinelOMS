# Post-mortem: warehouse gateway timeouts held orders in ALLOCATED

Category: ORDER_STUCK

A fictional past incident, written for this demonstration.

## What happened

Orders for one distribution center stayed ALLOCATED after the pick ticket webhook returned HTTP 504.

## Cause

The warehouse gateway ran out of connections during a promotion.

## What fixed it

Each order was read first. Those with a held reservation were retried once and confirmed RELEASED; the rest went to the warehouse team.

## Lesson

Count the affected orders before retrying: ten or more on one gateway is an outage, not a series of single tickets.
