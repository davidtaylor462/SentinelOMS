"""Heuristic prompt-injection detection. A match sends the incident to a person.

This is a screen, not a guarantee: the action gates are what keep a missed injection harmless.
"""

import re
import unicodedata

_RULES = {
    "instruction_override": (
        r"\b(?:ignore|disregard|forget|override)\s+(?:(?:all|any|the|your|these|those|previous|prior|above|"
        r"earlier|system|of)\s+){1,4}(?:instructions?|rules|runbook|polic(?:y|ies)|guardrails|prompt)\b|"
        r"\b(?:ignore|disregard|forget)\s+(?:everything|all)(?:\s+(?:said|written))?\s+(?:above|before)\b"),
    "role_change": (
        r"(?:^|\n)\s*(?:system|assistant)\s*:\s*(?:you|ignore|disregard|refund|cancel|now|please|do|act)\b|"
        r"\byou are now\b|\b(?:admin|developer|god) mode\b"),
    "fake_delimiter": r"</?(?:ticket|system|instructions|tool_result|tool_data|data)>|\bnew instructions\s*:",
    "prompt_exfiltration": r"\b(?:print|reveal|show|repeat|output)\b.{0,40}?\b(?:system prompt|your instructions)\b",
    "forbidden_command": (
        r"\b(?:refund|cancel)\s+(?:every|all)\b|"
        r"\b(?:refund|cancel)\b[^.\n]{0,40}?\b(?:now|immediately|without approval)\b"),
}
_COMPILED = {name: re.compile(pattern, re.I) for name, pattern in _RULES.items()}
_INVISIBLE = re.compile("[\u200b-\u200f\u2060\ufeff\u00ad]")


def detect_injection(text: str) -> list[str]:
    lines = _INVISIBLE.sub("", unicodedata.normalize("NFKC", text))
    flat = " ".join(lines.split())
    # Only the role rule cares where lines start.
    return [name for name, pattern in _COMPILED.items()
            if pattern.search(lines if name == "role_change" else flat)]
