import pytest

from agents.evidence import assess
from agents.investigator import investigate
from agents.llm_offline import OfflineModel
from agents.schemas import Category
from agents.tools import ReadTools
from guardrails.pii_scrubber import Scrubber


def run(oms, order_id, category):
    order = oms.order(order_id)
    scrubber = Scrubber()
    scrubber.register_customer(order["customer"])
    tools = ReadTools(oms, scrubber, order)
    investigate(OfflineModel(), Category(category), order, [], "ticket", tools)
    return order, tools.records


def brief(action):
    return (action.type.value, action.target_location_id, action.location_id, action.ledger, action.delta)


@pytest.mark.parametrize("order_id, category, actions, escalate_after", [
    ("ORD-99421", "ORDER_STUCK", [("RETRY_WEBHOOK", None, None, None, None)], False),
    ("ORD-99500", "INVENTORY_ATP_MISMATCH", [("ADJUST_INVENTORY", None, "DC-01", "ecom_on_hand", -8)], True),
    ("ORD-99610", "PAYMENT_CAPTURE_FAIL", [], True),
    ("ORD-99730", "BOPIS_SLA_RISK", [
        ("REROUTE", "DC-01", None, None, None),
        ("RETRY_WEBHOOK", None, None, None, None),
        ("ADJUST_INVENTORY", None, "STORE-104", "on_hand", -1),
        ("ADJUST_INVENTORY", None, "STORE-104", "ecom_on_hand", -1)], False),
])
def test_seeded_assessments(oms, now, order_id, category, actions, escalate_after):
    order, records = run(oms, order_id, category)
    assessment = assess(Category(category), order, records, now)
    assert assessment.evidence_score == 1.0
    assert [brief(a) for a in assessment.actions] == actions
    assert assessment.escalate_after is escalate_after


@pytest.mark.parametrize("category", [c.value for c in Category])
def test_missing_evidence_proposes_nothing(oms, now, category):
    assessment = assess(Category(category), oms.order("ORD-99421"), [], now)
    assert assessment.evidence_score == 0 and assessment.actions == []
    assert assessment.escalate_reason


def test_503_instead_of_504_lowers_score(oms, store, now):
    for entry in store.logs["corr-99421"]:
        entry.http_status = 503
    order, records = run(oms, "ORD-99421", "ORDER_STUCK")
    assessment = assess(Category.ORDER_STUCK, order, records, now)
    assert assessment.evidence_score == 0.75 and len(assessment.actions) == 1


def test_lost_reservation_blocks_the_retry(oms, store, now):
    store.inventory[("SKU-TSHIRT-BLK-M", "DC-02")].reserved = 0
    order, records = run(oms, "ORD-99421", "ORDER_STUCK")
    assert assess(Category.ORDER_STUCK, order, records, now).actions == []


def test_reroute_prefers_a_store_over_a_warehouse(oms, store, now):
    stocked = store.inventory[("SKU-HEADPHONES-01", "DC-01")]
    store.inventory[("SKU-HEADPHONES-01", "STORE-117")] = stocked.model_copy(
        update={"location_id": "STORE-117", "on_hand": 4})
    order, records = run(oms, "ORD-99730", "BOPIS_SLA_RISK")
    assert assess(Category.BOPIS_SLA_RISK, order, records, now).actions[0].target_location_id == "STORE-117"
