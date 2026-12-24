"""Makes text inert before it is posted to Slack or Jira.

Ticket text, OMS data and model output can all carry markup. This stops channel pings, mentions
and clickable links; it does not judge what the words ask a reader to do.
"""

import re
from typing import Any

_RULES = [
    (re.compile("&"), "&amp;"),
    (re.compile("<"), "&lt;"),
    (re.compile(">"), "&gt;"),
    (re.compile(r"@(?=\w)"), "@\u200b"),                                  # @here, @channel, @name
    (re.compile(r"\[~"), "[\u200b~"),                                     # Jira user mention
    (re.compile(r"://"), "[:]//"),
    (re.compile(r"(?<![\w:\]])//(?=[^\s/])"), "/[/]"),                       # //host/path
    (re.compile(r"(\[[^\]\n]*)\|"), "\\1\u00a6"),                              # Jira [text|target]
    (re.compile(r"(?i)\b(javascript|vbscript|data|mailto|tel):(?=\S)"), r"\1[:]"),
    (re.compile(r"(?i)\bwww\."), "www[.]"),
    (re.compile(r"\b(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\b"), r"\1[.]\2[.]\3[.]\4"),
]
# Any "word.letters" may be a domain. Runbook file names are the one thing kept whole.
_DOMAIN_DOT = re.compile(r"\b(sop_[a-z_]+\.md)(?![\w/])|(?<=[\w-])\.(?=[^\W\d_]{2,}(?!\w))")


def defang(value: Any) -> Any:
    """Apply to every string in a value about to be sent."""
    if isinstance(value, str):
        for pattern, replacement in _RULES:
            value = pattern.sub(replacement, value)
        return _DOMAIN_DOT.sub(lambda match: match.group(1) or "[.]", value)
    if isinstance(value, dict):
        return {k: defang(v) for k, v in value.items()}
    if isinstance(value, list):
        return [defang(v) for v in value]
    return value
