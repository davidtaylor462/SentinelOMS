"""The UI's only way to the system: the public HTTP API, plus the simulator's reset."""

import json
import os
from collections.abc import Iterator

import httpx


class ApiError(Exception):
    def __init__(self, message: str, status: int | None = None, code: str | None = None):
        super().__init__(message)
        self.status, self.code = status, code


class Api:
    def __init__(self, base_url: str | None = None, token: str | None = None,
                 oms_url: str | None = None, http=None):
        self.http = http or httpx.Client(
            base_url=base_url or os.environ.get("SENTINEL_API_URL", "http://127.0.0.1:8001"),
            timeout=120)  # a live investigation takes a while
        self.oms_url = oms_url or os.environ.get("OMS_URL", "http://127.0.0.1:8000")
        self.headers = {"Authorization": f"Bearer {token}"} if token else {}

    def _call(self, method: str, path: str, **kwargs):
        try:
            response = self.http.request(method, path, headers=self.headers, **kwargs)
        except httpx.HTTPError as error:
            raise ApiError(f"{type(error).__name__}: {error}") from error
        if response.is_error:
            raise _error(response)
        return response.json()

    def me(self) -> dict:
        return self._call("GET", "/me")

    def runbooks(self) -> dict[str, str]:
        return self._call("GET", "/runbooks")

    def incidents(self, status: str | None = None) -> list[dict]:
        return self._call("GET", "/incidents", params={"status": status} if status else None)

    def incident(self, incident_id: str) -> dict:
        return self._call("GET", f"/incidents/{incident_id}")

    def decide(self, incident_id: str, approved: bool, approver: str) -> dict:
        return self._call("POST", f"/incidents/{incident_id}/decision",
                          json={"approved": approved, "approver": approver or None})

    def submit_stream(self, ticket: dict) -> Iterator[dict]:
        """Yields step events, then the result. Never retried: it could run actions twice."""
        lost = "The answer was cut off. The incident may still be running: check the queue."
        try:
            with self.http.stream("POST", "/incidents/stream", json=ticket,
                                  headers=self.headers) as response:
                if response.is_error:
                    response.read()
                    raise _error(response)
                for line in response.iter_lines():
                    event = json.loads(line)
                    if "error" in event:
                        raise ApiError(event["error"]["message"], code=event["error"].get("code"))
                    yield event
                    if "result" in event:
                        return
        except (httpx.HTTPError, json.JSONDecodeError) as error:
            raise ApiError(f"{lost} ({type(error).__name__})") from error
        raise ApiError(lost)

    def reset_simulator(self) -> None:
        try:
            httpx.post(f"{self.oms_url}/oms/admin/reset", timeout=10).raise_for_status()
        except httpx.HTTPError as error:
            raise ApiError(f"{type(error).__name__}: {error}") from error


def _error(response) -> ApiError:
    try:
        body = response.json()
        message = body.get("message") or body.get("detail")
    except ValueError:
        message = None
    return ApiError(str(message or f"HTTP {response.status_code}"), response.status_code)
