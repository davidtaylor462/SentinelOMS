import pytest

from evals import run_evals
from evals.metrics import gate, score

from test_metrics import escalation, run

NO_CREDENTIALS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE")


@pytest.fixture
def no_calls(monkeypatch, tmp_path):
    for name in NO_CREDENTIALS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))

    def forbidden(*args, **kwargs):
        raise AssertionError("cases ran before the run was allowed")

    monkeypatch.setattr(run_evals, "run_cases", forbidden)


def test_live_without_credentials_exits_2_before_any_case(no_calls, capsys):
    assert run_evals.main(["--live", "--yes"]) == 2
    assert "ANTHROPIC_API_KEY" in capsys.readouterr().err


def test_live_without_the_evals_group_exits_2(no_calls, monkeypatch, capsys):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-key")
    monkeypatch.setattr(run_evals, "judge_installed", lambda: False)
    assert run_evals.main(["--live", "--yes"]) == 2
    assert "uv sync --group evals" in capsys.readouterr().err


@pytest.mark.parametrize("answer", ["", "y", "no"])
def test_live_needs_a_typed_yes(no_calls, monkeypatch, capsys, answer):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-key")
    monkeypatch.setattr(run_evals, "judge_installed", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt="": answer)
    assert run_evals.main(["--live"]) == 2
    shown = capsys.readouterr().out
    assert "22 cases" in shown and "claude-opus-5-6" in shown and "$" in shown


def graded(grades):
    report = score([run(), escalation()], "live", grades)
    return report.metrics["faithfulness"], [f for f in gate(report) if "judge" in f]


def test_grades_are_averaged():
    both = {"faithfulness": 1.0, "resolution_quality": 0.5}
    assert graded({"A": both, "E": both | {"faithfulness": 0.8}}) == (pytest.approx(0.9), [])


def test_a_judge_error_leaves_no_score_and_fails_the_gate():
    faithfulness, reasons = graded({"A": {"faithfulness": None, "resolution_quality": None}})
    assert faithfulness is None and reasons
