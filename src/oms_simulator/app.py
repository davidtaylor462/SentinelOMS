"""HTTP routes for the OMS simulator. Business rules live in `store`.

Handlers are `async def` and never await, so each request runs to completion on the
event loop and two writes cannot interleave.
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from .errors import OmsError
from .models import InventoryPosition, LogEntry, Order, PaymentLedger
from .store import Ledger, Store


class RerouteRequest(BaseModel):
    target_location_id: str
    reason: str


class AdjustRequest(BaseModel):
    location_id: str
    delta: int
    reason: str
    ledger: Ledger = "on_hand"


def create_app(store: Store | None = None) -> FastAPI:
    store = store or Store()
    app = FastAPI(title="SentinelOMS simulator")

    @app.exception_handler(OmsError)
    async def oms_error(_: Request, error: OmsError) -> JSONResponse:
        return JSONResponse({"code": error.code, "message": error.message}, error.status_code)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/oms/orders/{order_id}")
    async def get_order(order_id: str) -> Order:
        return store.order(order_id)

    @app.get("/oms/inventory/{sku}")
    async def get_inventory(sku: str, warehouse_id: str | None = None) -> list[InventoryPosition]:
        return store.positions(sku, warehouse_id)

    @app.get("/oms/payments/{order_id}")
    async def get_payments(order_id: str) -> PaymentLedger:
        return store.payment(order_id)

    @app.get("/oms/logs/{correlation_id}")
    async def get_logs(correlation_id: str) -> list[LogEntry]:
        return store.log_entries(correlation_id)

    @app.post("/oms/orders/{order_id}/retry-webhook")
    async def retry_webhook(order_id: str) -> Order:
        return store.retry_webhook(order_id)

    @app.post("/oms/orders/{order_id}/reroute")
    async def reroute(order_id: str, body: RerouteRequest) -> Order:
        return store.reroute(order_id, body.target_location_id, body.reason)

    @app.post("/oms/inventory/{sku}/adjust")
    async def adjust_inventory(sku: str, body: AdjustRequest) -> InventoryPosition:
        return store.adjust_inventory(sku, body.location_id, body.delta, body.reason, body.ledger)

    @app.post("/oms/admin/fail-retries/{order_id}")
    async def fail_retries(order_id: str) -> dict[str, str]:
        """Test switch: make webhook retries for this order fail until reset."""
        store.failing_retries.add(store.order(order_id).order_id)
        return {"status": "retries will fail"}

    @app.post("/oms/admin/reset")
    async def reset() -> dict[str, str]:
        store.reset()
        return {"status": "reset"}

    return app


app = create_app()
