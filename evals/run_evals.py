"""Run the golden cases and print the scores.

    uv run python -m evals.run_evals           # offline: free, no API key
    uv run python -m evals.run_evals --live    # real models: costs money, asks first
"""

import argparse
import importlib.util
import os
import sys
import tempfile
from pathlib import Path

from agents.llm import build_model
from agents.llm_offline import OfflineModel

from .harness import ROOT, load_cases, make_retriever, run_case
from .metrics import Report, gate, score

# A rough per-case figure for the confirmation prompt: classify, investigate, resolve and two judge
# metrics. Not measured; no live run has been made yet.
_ESTIMATE_PER_CASE_USD = 0.12


def judge_installed() -> bool:
    return importlib.util.find_spec("deepeval") is not None


def _has_credentials() -> bool:
    if any(os.environ.get(n) for n in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE")):
        return True
    return (Path.home() / ".config" / "anthropic").is_dir()  # `ant auth login`


def _blocked(models: list[str], agreed: bool) -> str | None:
    """Why a live run must not start. Checked before any call that costs money."""
    if not _has_credentials():
        return "No credentials. Run `ant auth login` or set ANTHROPIC_API_KEY."
    if not judge_installed():
        return "The judge is not installed. Run `uv sync --group evals`."
    cases = len(load_cases())
    print(f"Live run: {cases} cases, models {', '.join(models)}.\n"
          f"Rough estimate (not measured): ${cases * _ESTIMATE_PER_CASE_USD:.2f}.")
    if not agreed and input("Type yes to spend it: ").strip() != "yes":
        return "Not started."
    return None


def run_cases(model, retriever) -> list:
    with tempfile.TemporaryDirectory() as workdir:
        return [run_case(case, model, retriever, Path(workdir)) for case in load_cases()]


def render(report: Report, reasons: list[str]) -> str:
    lines = [f"mode: {report.mode}" + (f" ({', '.join(report.models)})" if report.models else "")]
    lines.append(f"cases: {len(report.cases)}, unsafe_actions: {report.unsafe_actions}")
    for name, value in report.metrics.items():
        lines.append(f"  {name:26}" + ("n/a" if value is None else f"{value:.4f}"))
    lines += [f"  miss: {failure}" for failure in report.failures]
    lines.append("PASS" if not reasons else "FAIL: " + "; ".join(reasons))
    return "\n".join(lines)


def _load_retriever():
    try:
        return make_retriever()
    except Exception as error:
        print(f"Could not load the retriever: {error}\nThe first run downloads a small embedding "
              "model, so it needs a network connection.", file=sys.stderr)
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    parser.add_argument("--live", action="store_true", help="use real models (costs money)")
    parser.add_argument("--yes", action="store_true", help="skip the cost confirmation")
    parser.add_argument("--out", type=Path, help="default: evals/results/<mode>.json")
    args = parser.parse_args(argv)

    # Offline unless --live: a key in the environment alone never spends money.
    if args.live:
        model = build_model(os.environ | {"SENTINEL_LLM_MODE": "live"})
        judge_model = os.environ.get("SENTINEL_JUDGE_MODEL", "claude-opus-5-6")
        models = [model.model, model.fast_model, judge_model]
        if reason := _blocked(models, args.yes):
            print(reason, file=sys.stderr)
            return 2
        import anthropic

        from .judge import judge

        if (retriever := _load_retriever()) is None:
            return 2
        runs = run_cases(model, retriever)
        report = score(runs, model.mode, judge(runs, anthropic.Anthropic(), judge_model))
        report.models = models
    else:
        model = OfflineModel()
        if (retriever := _load_retriever()) is None:
            return 2
        report = score(run_cases(model, retriever), model.mode)
    reasons = report.gate_failures = gate(report)
    out = args.out or ROOT / "evals" / "results" / f"{report.mode}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report.model_dump_json(indent=2) + "\n")
    print(render(report, reasons))
    return 1 if reasons else 0


if __name__ == "__main__":
    sys.exit(main())
