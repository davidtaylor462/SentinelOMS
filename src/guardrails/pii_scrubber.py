"""Reversible redaction of customer data before it reaches a model or an integration."""

import re
from functools import lru_cache
from typing import Any

_KEYS = {
    "name": "NAME", "first_name": "NAME", "last_name": "NAME", "email": "EMAIL", "phone": "PHONE",
    "address": "ADDRESS", "street": "ADDRESS", "city": "ADDRESS", "zip": "ADDRESS",
    "postal_code": "ADDRESS", "postcode": "ADDRESS", "card_last4": "CARD", "card_number": "CARD",
}
_SUFFIX = ("Street|St|Avenue|Ave|Road|Rd|Way|Place|Pl|Terrace|Parkway|Pkwy|Circle|Square|Highway|Hwy|"
           "Crescent|Close|Drive|Dr|Lane|Ln|Court|Ct|Boulevard|Blvd")

# Order matters: longer, more specific patterns run first.
_PATTERNS = [
    ("EMAIL", re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")),
    ("CARD", re.compile(r"\b(?:\d[ -]?){12,18}\d\b")),
    ("CARD", re.compile(r"(?i)(?:\blast\s*(?:four|4)(?:\s+digits)?|\bending(?:\s+(?:in|with))?|\bx{1,4}|\*{2,4})"
                        r"\s*[:#]?\s*(?P<value>\d{4})\b")),
    ("CARD", re.compile(r"(?i)\b(?:card|visa|mastercard|amex)\b[^.\n\d]{0,20}?\b(?P<value>\d{4})\b")),
    ("PHONE", re.compile(r"(?<![\w-])\+\d[\d ().-]{6,}\d")),
    ("PHONE", re.compile(r"(?<![\w-])(?:\+?1[ .-]?)?(?:\(\d{3}\)[ .-]?|\d{3}[ .-])?\d{3}[ .-]\d{4}(?![\w-])")),
    ("ADDRESS", re.compile(
        r"(?i)\b\d{1,5}\s+(?:[A-Za-z]+\s){1,3}(?:street|st|avenue|ave|road|rd|lane|ln|court|ct|drive|dr|boulevard|blvd)\b")),
    # Further street types only count when capitalised, so ordinary phrases are left alone.
    ("ADDRESS", re.compile(
        rf"\b\d{{1,5}}[A-Z]?\s+(?:[NSEW]\.?\s+)?(?:(?:[A-Z][A-Za-z]*|\d{{1,3}}(?:st|nd|rd|th))\s+){{1,3}}(?:{_SUFFIX})\b")),
    ("ADDRESS", re.compile(r"(?i)\bP\.?\s?O\.?\s?Box\s+\d+")),
    ("ADDRESS", re.compile(r"\b\d{1,5},?\s+(?:[Rr]ue|[Vv]ia|[Cc]alle)\s+(?:(?:de|du|des|la|le)\s+)?[A-Z][\w'-]+")),
]

# System identifiers and timestamps are never personal data.
_IDENTIFIER = re.compile(
    r"\b(?:ORD|SKU|DC|STORE|SHP|AUTH|OMS)-[A-Za-z0-9-]+|\bcorr-[A-Za-z0-9-]+|"
    r"\b\d{4}-\d{2}-\d{2}(?:T[\d:.]+(?:Z|[+-]\d{2}:\d{2})?)?")

_TOKEN = re.compile(r"<(?:NAME|EMAIL|PHONE|ADDRESS|CARD)_\d+>")
_ENTITIES = {"PERSON": "NAME", "EMAIL_ADDRESS": "EMAIL", "PHONE_NUMBER": "PHONE", "CREDIT_CARD": "CARD"}


@lru_cache(maxsize=1)
def _analyzer():
    from presidio_analyzer import AnalyzerEngine
    from presidio_analyzer.nlp_engine import NlpEngineProvider

    engine = NlpEngineProvider(nlp_configuration={
        "nlp_engine_name": "spacy",
        "models": [{"lang_code": "en", "model_name": "en_core_web_sm"}],
    }).create_engine()
    return AnalyzerEngine(nlp_engine=engine, supported_languages=["en"])


class Scrubber:
    def __init__(self):
        self.mapping: dict[str, str] = {}  # token -> original
        self._tokens: dict[str, str] = {}  # original -> token
        self._known: dict[str, str] = {}   # registered value -> kind
        self._phones: list[re.Pattern] = []  # registered numbers, however they are punctuated

    def register_customer(self, customer: dict) -> None:
        for key, value in customer.items():
            if key in _KEYS and value:
                self._known[str(value)] = _KEYS[key]
        for part in str(customer.get("name", "")).split():
            if len(part) > 2:
                self._known[part] = "NAME"
        for part in str(customer.get("address", "")).split(","):
            if len(part.strip()) > 3:
                self._known[part.strip()] = "ADDRESS"
        digits = re.sub(r"\D", "", str(customer.get("phone", "")))
        if len(digits) >= 7:
            joined = r"[\s().-]*".join(digits)
            self._phones.append(re.compile(rf"(?<!\d){joined}(?!\d)"))

    def redact(self, text: str, *, prose: bool = True) -> str:
        for value in sorted(self._known, key=len, reverse=True):
            pattern = rf"(?<!\w){re.escape(value)}(?!\w)"
            text = re.sub(pattern, lambda m, kind=self._known[value]: self._token(kind, m.group()), text, flags=re.I)
        for pattern in self._phones:
            text = self._replace(text, [(*m.span(), "PHONE") for m in pattern.finditer(text)])
        for kind, pattern in _PATTERNS:
            text = self._replace(text, [(*m.span("value" if "value" in m.groupdict() else 0), kind)
                                        for m in pattern.finditer(text)])
        if not prose:
            return text
        found = _analyzer().analyze(text=text, language="en", entities=list(_ENTITIES))
        return self._replace(text, [(r.start, r.end, _ENTITIES[r.entity_type]) for r in found])

    def redact_data(self, value: Any) -> Any:
        if isinstance(value, dict):
            return {k: self._hide(_KEYS[k], v) if k in _KEYS else self.redact_data(v)
                    for k, v in value.items()}
        if isinstance(value, list):
            return [self.redact_data(v) for v in value]
        if isinstance(value, str):
            # The name model misfires on bare codes, so it only reads prose.
            return self.redact(value, prose=" " in value)
        return value

    def _hide(self, kind: str, value: Any) -> Any:
        """Tokenize everything under a sensitive key, whatever its type or shape."""
        if isinstance(value, dict):
            return {k: self._hide(kind, v) for k, v in value.items()}
        if isinstance(value, list):
            return [self._hide(kind, v) for v in value]
        return value if value in (None, "") else self._token(kind, str(value))

    def rehydrate(self, text: str) -> str:
        return _TOKEN.sub(lambda m: self.mapping.get(m.group(), m.group()), text)

    def _replace(self, text: str, spans: list[tuple[int, int, str]]) -> str:
        protected = sorted([m.span() for m in _IDENTIFIER.finditer(text)]
                           + [m.span() for m in _TOKEN.finditer(text)])
        pieces = []
        for start, end, kind in spans:
            # Keep the parts of a match that lie outside identifiers instead of dropping it all.
            for s, e in protected:
                if start < e and s < end:
                    pieces.append((start, s, kind))
                    start = e
            pieces.append((start, end, kind))
        done_from = len(text)
        for start, end, kind in sorted(pieces, reverse=True):
            end = min(end, done_from)
            piece = text[start:end]
            start += len(piece) - len(piece.lstrip(" -,;:\u2013\u2014"))
            end -= len(piece) - len(piece.rstrip(" -,;:\u2013\u2014"))
            if sum(c.isalnum() for c in text[start:end]) < 2:
                continue
            text = text[:start] + self._token(kind, text[start:end]) + text[end:]
            done_from = start
        return text

    def _token(self, kind: str, original: str) -> str:
        if original not in self._tokens:
            number = sum(t.startswith(f"<{kind}_") for t in self.mapping) + 1
            token = f"<{kind}_{number}>"
            self._tokens[original] = token
            self.mapping[token] = original
        return self._tokens[original]
