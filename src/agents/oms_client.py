"""HTTP access to the OMS. The agent has no other way in."""


class OmsCallError(Exception):
    def __init__(self, code: str, status: int, message: str = ""):
        super().__init__(f"{code} ({status}) {message}".strip())
        self.code = code
        self.status = status


class OmsClient:
    def __init__(self, http):
        """`http` is an httpx-style client with the OMS base URL already set."""
        self.http = http

    def order(self, order_id: str) -> dict:
        return self._get(f"/oms/orders/{order_id}")

    def inventory(self, sku: str, warehouse_id: str | None = None) -> list[dict]:
        return self._get(f"/oms/inventory/{sku}",
                         params={"warehouse_id": warehouse_id} if warehouse_id else None)

    def payments(self, order_id: str) -> dict:
        return self._get(f"/oms/payments/{order_id}")

    def logs(self, correlation_id: str) -> list[dict]:
        return self._get(f"/oms/logs/{correlation_id}")

    def retry_webhook(self, order_id: str) -> dict:
        return self._send(self.http.post, f"/oms/orders/{order_id}/retry-webhook")

    def reroute(self, order_id: str, target: str, reason: str) -> dict:
        return self._send(self.http.post, f"/oms/orders/{order_id}/reroute",
                          json={"target_location_id": target, "reason": reason})

    def adjust(self, sku: str, location_id: str, delta: int, ledger: str, reason: str) -> dict:
        return self._send(self.http.post, f"/oms/inventory/{sku}/adjust", json={
            "location_id": location_id, "delta": delta, "ledger": ledger, "reason": reason})

    def _get(self, path: str, params: dict | None = None):
        return self._send(self.http.get, path, params=params)

    def _send(self, method, path: str, **kwargs):
        if kwargs.get("params") is None:
            kwargs.pop("params", None)
        try:
            response = method(path, **kwargs)
        except Exception as error:  # transport errors differ between httpx versions
            raise OmsCallError("UNREACHABLE", 0, str(error)) from error
        if response.status_code >= 400:
            try:
                code = response.json()["code"]
            except (ValueError, KeyError, TypeError):
                code = "HTTP_ERROR"
            raise OmsCallError(code, response.status_code, path)
        try:
            return response.json()
        except ValueError as error:
            raise OmsCallError("BAD_RESPONSE", response.status_code, path) from error
