from fake_api import HOSTILE, FakeApi, incident, plain, rendered, start

WAITING = incident()
ESCALATED = incident(incident_id="ui-2", status="ESCALATED", ticket="OMS-1", severity="P1",
                     escalation_reason="P1 incidents always go to a person.")


def test_empty_queue_says_so():
    at = start(FakeApi())
    assert "Nothing is waiting for approval." in rendered(at, ("info",))
    assert "No escalations." in rendered(at, ("info",))


def test_approve_and_reject_send_the_name():
    for key, approved in (("approve-ui-1", True), ("reject-ui-1", False)):
        api = FakeApi(incidents=[WAITING])
        at = start(api)
        at.text_input(key="approver").set_value("Ada").run()
        at.button(key=key).click().run()
        assert api.decisions == [("ui-1", approved, "Ada")] and not at.exception


def test_the_queue_shows_targets_and_checks():
    at = start(FakeApi(incidents=[WAITING]))
    tables = " ".join(str(d.value.to_dict()) for d in at.dataframe)
    assert "DC-01" in tables and "pick short logged" in tables
    assert "Phantom stock." in plain(at)


def test_a_name_is_required():
    api = FakeApi(incidents=[WAITING])
    at = start(api).button(key="approve-ui-1").click().run()
    assert api.decisions == [] and "Enter your name" in rendered(at, ("warning",))


def test_the_token_names_the_approver():
    api = FakeApi(incidents=[WAITING], role="approver", name="Ada")
    at = start(api)
    assert at.text_input(key="approver").disabled and at.text_input(key="approver").value == "Ada"
    at.button(key="approve-ui-1").click().run()
    assert api.decisions == [("ui-1", True, "Ada")]


def test_other_roles_cannot_decide():
    at = start(FakeApi(incidents=[WAITING], role="operator", name="Olu"))
    assert at.button(key="approve-ui-1").disabled and at.button(key="reject-ui-1").disabled


def test_an_already_decided_incident_runs_nothing():
    api = FakeApi(incidents=[WAITING])
    api.stale = True
    at = start(api)
    at.text_input(key="approver").set_value("Ada").run()
    at.button(key="approve-ui-1").click().run()
    assert "no longer waiting" in rendered(at, ("warning",)) and not at.exception


def test_queue_text_is_plain():
    at = start(FakeApi(incidents=[incident(root_cause=HOSTILE),
                                  ESCALATED | {"escalation_reason": HOSTILE}]))
    assert HOSTILE in plain(at) and "evil" not in rendered(at)


def test_escalations_are_listed():
    at = start(FakeApi(incidents=[ESCALATED]))
    tables = " ".join(str(d.value.to_dict()) for d in at.dataframe)
    assert "OMS-1" in tables and "P1 incidents" in tables


def test_unfinished_incidents_are_listed():
    at = start(FakeApi(incidents=[incident(incident_id="ui-stuck", status="INCOMPLETE")]))
    assert any("ui-stuck" in str(table.value) for table in at.dataframe)
