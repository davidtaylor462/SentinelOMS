import pytest

from agents.schemas import Category


@pytest.mark.parametrize("query, source", [
    ("order stuck in allocated after webhook 504", "sop_stuck_orders.md"),
    ("POS and website stock counts disagree", "sop_inventory_atp_drift.md"),
    ("second shipment card authorization expired", "sop_payment_split_shipment.md"),
    ("associate cannot find item for store pickup", "sop_bopis_sla_reroute.md"),
])
def test_top_hit_is_the_right_runbook(retriever, query, source):
    assert retriever.search(query)[0].source == source


def test_category_restricts_results(retriever):
    hits = retriever.search("escalate", k=6, category=Category.ORDER_STUCK)
    assert {h.source for h in hits} == {"sop_stuck_orders.md"}
    assert len(hits) == 6
    assert all(h.id == f"{h.source}#{h.section}" for h in hits)


def test_category_without_a_runbook_searches_everything(retriever):
    assert retriever.search("webhook timeout", category=Category.UNKNOWN)
