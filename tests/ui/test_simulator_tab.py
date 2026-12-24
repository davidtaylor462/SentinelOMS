from fake_api import HOSTILE, FakeApi, incident, plain, rendered, start


def submit(at, text="ORD-99730 pickup not staged"):
    at.text_area(key="ticket").set_value(text).run()
    return at.button(key="submit").click().run()


def test_a_submitted_ticket_shows_steps_redaction_and_citations():
    at = submit(start(FakeApi()), "ORD-99730 pickup for Riley Chen")
    assert not at.exception
    shown = plain(at)
    for part in ("classify", "Riley Chen", "<NAME_1>", "Reroute only after approval.",
                 "store.pick_short", "Phantom stock."):
        assert part in shown, part


def test_hostile_text_is_never_rendered_as_markdown():
    hostile = incident(root_cause=HOSTILE, redacted_text=HOSTILE, evidence=HOSTILE,
                       category=HOSTILE, escalation_reason=HOSTILE)
    at = submit(start(FakeApi(hostile)), HOSTILE)
    assert HOSTILE in plain(at)
    assert "evil" not in rendered(at)
    assert all("evil" not in (s.label or "") for s in at.get("status"))


def test_one_click_submits_once_and_the_result_stays():
    api = FakeApi()
    at = submit(start(api)).run().run()
    assert len(api.submits) == 1 and "Phantom stock." in plain(at)


def test_an_unreachable_api_is_one_message():
    api = FakeApi()
    api.down = True
    at = start(api)
    assert not at.exception and len(at.error) == 1
    assert not at.button


def test_a_viewer_cannot_submit():
    at = start(FakeApi(role="viewer", name="Vic"))
    assert at.button(key="submit").disabled


def test_reset_calls_the_simulator():
    api = FakeApi()
    start(api).button(key="reset").click().run()
    assert api.resets == 1


def test_submitting_again_before_an_answer_keeps_the_id_and_shows_that_incident():
    api = FakeApi()
    api.cut_off = True
    at = submit(start(api))
    api.cut_off = False
    at.button(key="submit").click().run()
    first, second = (t["incident_id"] for t in api.submits)
    assert first == second
    assert not at.exception and not at.error and "Phantom stock." in plain(at)


def test_submitting_again_after_an_answer_is_a_new_incident():
    api = FakeApi()
    submit(start(api)).button(key="submit").click().run()
    assert len({t["incident_id"] for t in api.submits}) == 2
