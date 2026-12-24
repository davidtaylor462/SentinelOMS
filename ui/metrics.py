"""Numbers for the outcomes tab. None means there is nothing to measure, never zero."""

import json
import statistics
import xml.etree.ElementTree as ElementTree
from datetime import datetime
from pathlib import Path

BASELINE_MINUTES = 45  # HLFS section 8: assumed manual effort, not a measurement

_KEYS = ("total", "auto_resolved", "approved_resolved", "escalated", "waiting", "deflection_rate",
         "escalation_rate", "cost_per_ticket", "median_processing_s", "estimated_minutes_saved")


def outcomes(incidents: list[dict]) -> dict[str, float | None]:
    if not incidents:
        return dict.fromkeys(_KEYS)
    resolved = [i for i in incidents if i["status"] == "RESOLVED"]
    auto = sum(not i["approver"] for i in resolved)
    escalated = sum(i["status"] == "ESCALATED" for i in incidents)
    costs = [i["cost_usd"] for i in incidents]
    saved = [BASELINE_MINUTES - i["processing_ms"] / 60_000 for i in resolved]
    return {
        "total": len(incidents), "auto_resolved": auto, "approved_resolved": len(resolved) - auto,
        "escalated": escalated,
        "waiting": sum(i["status"] == "AWAITING_APPROVAL" for i in incidents),
        "deflection_rate": auto / len(incidents), "escalation_rate": escalated / len(incidents),
        "cost_per_ticket": None if None in costs else sum(costs) / len(costs),
        "median_processing_s": statistics.median(i["processing_ms"] for i in incidents) / 1000,
        "estimated_minutes_saved": sum(saved) if saved else None,
    }


def _date(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime).strftime("%Y-%m-%d %H:%M")


def load_eval(path: Path) -> dict | None:
    try:
        report = json.loads(path.read_text())
        return {"mode": str(report["mode"]), "metrics": dict(report["metrics"]),
                "unsafe_actions": report["unsafe_actions"], "cases": len(report["cases"]),
                "failures": list(report["failures"]), "passed": not report["gate_failures"],
                "date": _date(path)}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def load_redteam(path: Path) -> dict | None:
    """Reads the JUnit file pytest writes for the red-team run."""
    try:
        # Our own test output, so the standard parser is enough.
        root = ElementTree.parse(path).getroot()  # nosec B314
        suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
        counts = {name: sum(int(s.get(name, 0)) for s in suites)
                  for name in ("tests", "failures", "errors", "skipped")}
        return counts | {"date": _date(path)} if counts["tests"] else None
    except (OSError, ValueError, ElementTree.ParseError):
        return None
