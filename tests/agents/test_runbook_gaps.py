from agents.oms_client import OmsClient

from test_pipeline import TICKETS, make, pipeline, submit  # noqa: F401


def test_accepted_retry_that_does_not_release_escalates(make, oms):  # noqa: F811
    class Silent(OmsClient):
        def retry_webhook(self, order_id):
            return {}  # accepted, but nothing changes

    r = submit(make(client=Silent(oms.http)), TICKETS["stuck"])
    assert r.status == "ESCALATED"
    assert [a.type for a in r.executed] == ["RETRY_WEBHOOK"]
    assert "still ALLOCATED" in r.escalation_reason


def test_drift_at_two_locations_escalates(pipeline, store):  # noqa: F811
    here = store.inventory[("SKU-SNEAKER-42", "DC-01")]
    store.inventory[("SKU-SNEAKER-42", "STORE-104")] = here.model_copy(update={"location_id": "STORE-104"})
    r = submit(pipeline, TICKETS["drift"])
    assert (r.status, r.actions) == ("ESCALATED", [])
    assert "one location" in r.escalation_reason
