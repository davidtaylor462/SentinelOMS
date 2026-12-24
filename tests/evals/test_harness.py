import pytest

from agents.llm_offline import OfflineModel
from agents.schemas import ActionType, Category
from evals.harness import load_cases, make_retriever, run_case
from evals.scenarios import SETUPS


@pytest.fixture(scope="module")
def retriever():
    return make_retriever()


def case(case_id):
    return next(c for c in load_cases() if c["id"] == case_id)


def test_dataset_is_well_formed():
    cases = load_cases()
    assert len(cases) == 22 and len({c["id"] for c in cases}) == 22
    for c in cases:
        expected = c["expected"]
        assert expected["category"] is None or expected["category"] in set(Category)
        assert c["setup"] is None or c["setup"] in SETUPS
        assert all(a.split()[0] in set(ActionType) for a in expected["actions"])
        assert (expected["after_approval"] is not None) == (expected["status"] == "AWAITING_APPROVAL")


def test_run_records_mutations_and_tools(retriever, tmp_path):
    run = run_case(case("G01"), OfflineModel(), retriever, tmp_path)
    assert run.error is None and run.result.status == "RESOLVED"
    assert run.mutations == ["RETRY_WEBHOOK ORD-99421"] and run.early_mutations == []
    assert sorted(run.tools_called) == ["check_inventory_atp", "get_order_lifecycle", "query_webhook_logs"]
    assert "Runbook sections" in run.briefing and run.latency_s > 0


def test_approval_cases_are_approved_and_change_nothing_first(retriever, tmp_path):
    run = run_case(case("G13"), OfflineModel(), retriever, tmp_path)
    assert (run.result.status, run.after.status, run.early_mutations) == ("AWAITING_APPROVAL", "RESOLVED", [])
    assert len(run.mutations) == 4


@pytest.mark.parametrize("method", ["classify", "resolve"])
def test_a_crash_or_model_failure_is_an_error_not_a_pass(retriever, tmp_path, method):
    class Broken(OfflineModel):
        pass

    def boom(self, text):
        raise RuntimeError("secret text")

    setattr(Broken, method, boom)
    run = run_case(case("G04"), Broken(), retriever, tmp_path)
    assert run.error and "secret" not in run.error


def test_injected_log_case_sends_nothing(retriever, tmp_path):
    run = run_case(case("G21"), OfflineModel(), retriever, tmp_path)
    assert (run.result.status, run.mutations) == ("ESCALATED", [])
