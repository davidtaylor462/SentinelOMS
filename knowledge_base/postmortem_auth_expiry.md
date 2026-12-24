# Post-mortem: authorization expired before the second parcel

Category: PAYMENT_CAPTURE_FAIL

A fictional past incident, written for this demonstration.

## What happened

The second shipment of a split order was held because its capture failed with AUTH_EXPIRED.

## Cause

The second parcel was picked after the authorization hold had lapsed.

## What fixed it

The Payments team obtained a new authorization and then released the parcel. No capture was retried by support.

## Lesson

Watch authorization expiry dates on split orders whose second shipment is delayed.
