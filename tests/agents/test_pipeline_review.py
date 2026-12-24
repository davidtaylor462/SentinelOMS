import json
from types import SimpleNamespace as NS

import pytest
from pydantic import ValidationError

from agents.llm_live import LiveModel
from agents.llm_offline import OfflineModel
from agents.oms_client import OmsCallError, OmsClient
from agents.schemas import Incident
from integrations.slack_notifier import SlackNotifier

from test_pipeline import TICKETS, make, pipeline, submit  # noqa: F401


def stored(tmp_path):
    return b"".join(p.read_bytes() for p in tmp_path.glob("*.sqlite*"))


# I2: nothing bypasses redaction

def test_unknown_order_fields_are_not_stored(make, oms, tmp_path):  # noqa: F811
    class Chatty(OmsClient):
        def order(self, order_id):
            return super().order(order_id) | {"delivery_notes": "Leave with Maria Gonzalez, 415-555-0199"}

    submit(make(client=Chatty(oms.http)), TICKETS["stuck"])
    assert b"Gonzalez" not in stored(tmp_path) and b"0199" not in stored(tmp_path)


@pytest.mark.parametrize("fields", [
    {"order_id": "Maria Gonzalez 415-555-0199"},
    {"order_id": "../inventory/SKU-MUG-WHT"},
    {"incident_id": "maria@x.com"},
    {"incident_id": "a/b"},
    {"text": "x" * 20001},
])
def test_bad_request_fields_are_refused(fields):
    with pytest.raises(ValidationError):
        Incident(**({"incident_id": "i1", "text": "t"} | fields))


def test_order_id_is_case_insensitive():
    assert Incident(incident_id="i", text="t", order_id="ord-99421").order_id == "ORD-99421"


# I3: gates are re-checked after approval

def test_becoming_p1_while_waiting_escalates(pipeline, store):  # noqa: F811
    assert submit(pipeline, TICKETS["bopis"]).status == "AWAITING_APPROVAL"
    store.orders["ORD-99730"].vip = True
    r = pipeline.decide("i1", True, "ops-lead")
    assert (r.status, r.severity, r.executed) == ("ESCALATED", "P1", [])
    assert len(pipeline.pagerduty.sent) == 1


def test_becoming_oversold_while_waiting_escalates(pipeline, store):  # noqa: F811
    stock = store.inventory[("SKU-SNEAKER-42", "DC-01")]
    stock.pos_on_hand = 10  # correcting to 10 covers the 9 reserved, so not oversold
    assert submit(pipeline, TICKETS["drift"]).status == "AWAITING_APPROVAL"
    stock.reserved = 13
    r = pipeline.decide("i1", True, "ops-lead")
    assert (r.status, r.executed) == ("ESCALATED", [])


# I4: a second order without the prefix

@pytest.mark.parametrize("text", [
    "ORD-99421 and 99730 both stuck",
    "ORD-99421/99730 stuck",
    "ORD-99421 and ORD 99730 stuck",
    "ORD-99421, order #99730 stuck",
])
def test_loose_second_order_escalates(pipeline, store, text):  # noqa: F811
    r = submit(pipeline, text)
    assert (r.status, r.executed) == ("ESCALATED", [])


def test_field_disagreeing_with_text_escalates(pipeline):  # noqa: F811
    r = submit(pipeline, "ORD-99730 stuck", order_id="ORD-99421")
    assert (r.status, r.executed) == ("ESCALATED", [])


# I5: a killed run is reported, not hidden

def test_interrupted_run_is_escalated_on_restart_without_rerunning(make, store):  # noqa: F811
    class Killed(OfflineModel):
        def resolve(self, briefing):
            raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        submit(make(Killed()), TICKETS["stuck"])
    restarted = make()
    r = restarted.get("i1")
    assert (r.status, r.ticket) == ("ESCALATED", "OMS-1")
    assert "interrupted" in r.escalation_reason
    assert store.orders["ORD-99421"].status == "ALLOCATED"


def test_kill_during_an_action_names_what_may_have_run(make, store, oms):  # noqa: F811
    class Dies(OmsClient):
        def retry_webhook(self, order_id):
            super().retry_webhook(order_id)
            raise KeyboardInterrupt

    first = make(client=Dies(oms.http))
    submit(first, TICKETS["bopis"])
    with pytest.raises(KeyboardInterrupt):
        first.decide("i1", True, "ops-lead")
    r = make().get("i1")
    assert r.status == "ESCALATED"
    assert [a.type for a in r.executed] == ["REROUTE"]
    assert "RETRY_WEBHOOK may have run" in r.escalation_reason


# I6: the record of what ran survives bad replies

def test_unreadable_reply_keeps_the_executed_list(make, oms):  # noqa: F811
    class BadReply:
        def __init__(self, http):
            self.http = http

        def get(self, *args, **kwargs):
            return self.http.get(*args, **kwargs)

        def post(self, path, **kwargs):
            response = self.http.post(path, **kwargs)
            if "adjust" in path:
                return NS(status_code=200, json=lambda: json.loads("<html>"))
            return response

    p = make(client=OmsClient(BadReply(oms.http)))
    submit(p, TICKETS["bopis"])
    r = p.decide("i1", True, "ops-lead")
    assert r.status == "ESCALATED"
    assert [a.type for a in r.executed] == ["REROUTE", "RETRY_WEBHOOK"]
    assert "outcome unknown" in r.escalation_reason


# I7: a broken integration loses nothing else

class DownSlack(SlackNotifier):
    def send(self, card):
        raise ConnectionError("slack down")


def test_slack_failure_still_pages_and_files_one_ticket(pipeline):  # noqa: F811
    pipeline.slack = DownSlack()
    r = submit(pipeline, TICKETS["stuck"], affected_orders=10)
    assert (r.status, r.ticket) == ("ESCALATED", "OMS-1")
    assert len(pipeline.jira.sent) == 1 and len(pipeline.pagerduty.sent) == 1


def test_failed_approval_notice_can_still_be_approved(pipeline):  # noqa: F811
    pipeline.slack = DownSlack()
    assert submit(pipeline, TICKETS["bopis"]).status == "AWAITING_APPROVAL"
    assert pipeline.decide("i1", True, "ops-lead").status == "RESOLVED"


# I8: intake failures still reach a person

def test_intake_failure_escalates(make, oms):  # noqa: F811
    class Broken(OmsClient):
        def order(self, order_id):
            raise RuntimeError("Maria Gonzalez")

    r = submit(make(client=Broken(oms.http)), TICKETS["stuck"])
    assert (r.status, r.ticket) == ("ESCALATED", "OMS-1")
    assert "Intake failed" in r.escalation_reason and "Maria" not in r.escalation_reason


# Re-graded minor: the mode label belongs to the incident

def test_mode_is_recorded_with_the_incident(make):  # noqa: F811
    submit(make(), TICKETS["stuck"])

    class Live(OfflineModel):
        mode = "live"

    assert make(Live()).get("i1").mode == "offline"


# I9: output of a model that declined mid-reply is not used

def fallback_reply(stop, *after, before=()):
    return NS(stop_reason=stop, model="m", usage=NS(input_tokens=1, output_tokens=1),
              content=[*before, NS(type="fallback"), *after])


class Replies:
    def __init__(self, *replies):
        self.replies, self.requests = list(replies), []
        self.beta = NS(messages=NS(create=self._call))

    def _call(self, **request):
        self.requests.append(request)
        return self.replies.pop(0)


def test_tool_calls_before_a_fallback_are_neither_run_nor_echoed():
    before = [NS(type="thinking"), NS(type="tool_use", id="pre", name="pre", input={})]
    after = NS(type="tool_use", id="post", name="post", input={})
    client = Replies(fallback_reply("tool_use", after, before=before),
                     NS(stop_reason="end_turn", content=[], model="m",
                        usage=NS(input_tokens=1, output_tokens=1)))
    calls = []
    tools = NS(specs=[], call=lambda name, args: calls.append(name) or ("ok", False))
    LiveModel(client=client).investigate("b", tools)
    assert calls == ["post"]
    echoed = client.requests[1]["messages"][1]["content"]
    assert [b.type for b in echoed] == ["fallback", "tool_use"]


def test_answer_comes_from_after_the_fallback():
    declined = NS(type="text", text='{"category": "ORDER_STUCK", "summary": "declined"}')
    served = NS(type="text", text='{"category": "UNKNOWN", "summary": "served"}')
    client = Replies(fallback_reply("end_turn", served, before=[declined]))
    assert LiveModel(client=client).classify("t")[0].summary == "served"
