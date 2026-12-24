import httpx
import pytest
from test_api import TICKET, api, runbooks  # noqa: F401  (fixtures)

from ui.client import Api, ApiError


def test_stream_and_list_against_the_real_api(api):
    client = Api(http=api)
    events = list(client.submit_stream(TICKET))
    assert events[-1]["result"]["status"] == "AWAITING_APPROVAL"
    assert [r["incident_id"] for r in client.incidents("AWAITING_APPROVAL")] == ["i1"]
    assert "sop_bopis_sla_reroute.md#Resolution" in client.runbooks()
    assert client.decide("i1", True, "ops")["status"] == "RESOLVED"


def test_errors_carry_the_api_message_and_status(api):
    client = Api(http=api)
    list(client.submit_stream(TICKET))
    with pytest.raises(ApiError, match="already exists"):
        list(client.submit_stream(TICKET))
    with pytest.raises(ApiError) as error:
        client.decide("nope", True, "ops")
    assert error.value.status == 404


def test_the_token_is_sent():
    seen = []

    def handler(request):
        seen.append(request.headers.get("authorization"))
        return httpx.Response(200, json={"role": "viewer", "name": "V"})

    http = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://api")
    Api(token="abc", http=http).me()
    assert seen == ["Bearer abc"]


@pytest.mark.parametrize("body", ["", '{"step": {"node": "classify"}}\n', "not json\n"])
def test_a_stream_without_a_result_is_an_error(body):
    http = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, text=body)),
                        base_url="http://api")
    with pytest.raises(ApiError):
        list(Api(http=http).submit_stream(TICKET))


def test_a_refused_connection_is_an_api_error():
    def refuse(request):
        raise httpx.ConnectError("refused")

    http = httpx.Client(transport=httpx.MockTransport(refuse), base_url="http://api")
    with pytest.raises(ApiError):
        Api(http=http).me()


def test_an_error_line_in_the_stream_keeps_its_code():
    line = '{"error": {"code": "DUPLICATE_INCIDENT", "message": "exists"}}\n'
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text=line))
    api = Api(http=httpx.Client(transport=transport, base_url="http://api"))
    with pytest.raises(ApiError) as caught:
        list(api.submit_stream({"incident_id": "a", "text": "b"}))
    assert caught.value.code == "DUPLICATE_INCIDENT"
