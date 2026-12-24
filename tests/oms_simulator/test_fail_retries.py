def test_flagged_retry_fails_and_leaves_order_allocated(client, store):
    assert client.post("/oms/admin/fail-retries/ORD-99421").status_code == 200
    response = client.post("/oms/orders/ORD-99421/retry-webhook")
    assert (response.status_code, response.json()["code"]) == (502, "WEBHOOK_FAILED")
    assert store.orders["ORD-99421"].status == "ALLOCATED"
    assert store.logs["corr-99421"][-1].http_status == 504
    store.reset()
    assert client.post("/oms/orders/ORD-99421/retry-webhook").status_code == 200


def test_fail_retries_needs_a_known_order(client):
    assert client.post("/oms/admin/fail-retries/ORD-0").status_code == 404
