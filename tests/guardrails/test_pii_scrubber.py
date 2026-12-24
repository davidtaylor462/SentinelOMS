import pytest

from guardrails.pii_scrubber import Scrubber


@pytest.mark.parametrize("raw", [
    "jordan@example.com", "555-0102", "(415) 555-0199", "4111 1111 1111 1111",
    "card ending 4242", "22 Test Avenue",
])
def test_patterns_are_redacted(raw):
    assert raw not in Scrubber().redact(f"Customer note: {raw} please")


def test_known_and_unknown_names_are_redacted():
    s = Scrubber()
    s.register_customer({"name": "Jordan Lee"})
    out = s.redact("Jordan Lee says their neighbour Maria Gonzalez will collect.")
    assert "Jordan" not in out and "Maria Gonzalez" not in out


def test_identifiers_and_times_survive():
    text = ("ORD-99421 corr-99421 SKU-TSHIRT-BLK-M DC-02 STORE-104 SHP-99610-2 AUTH-99610 "
            "2026-01-15T12:00:00Z HTTP 504")
    assert Scrubber().redact(text) == text


def test_data_redaction_and_round_trip():
    s = Scrubber()
    out = s.redact_data({"customer": {"name": "Sam Rivera", "phone": "555-0103"}, "card_last4": "3333",
                         "lines": [{"sku": "SKU-SNEAKER-42", "quantity": 1}]})
    assert "Sam" not in str(out) and "0103" not in str(out) and "3333" not in str(out)
    assert out["lines"] == [{"sku": "SKU-SNEAKER-42", "quantity": 1}]
    assert s.rehydrate(out["customer"]["name"]) == "Sam Rivera"


def test_same_value_gets_same_token():
    s = Scrubber()
    assert s.redact("a@example.com") == s.redact("a@example.com") == "<EMAIL_1>"


def test_single_word_values_in_unexpected_fields_are_redacted():
    s = Scrubber()
    s.register_customer({"name": "Jordan Lee"})
    out = s.redact_data({"contact": "555-0102", "note": "Jordan", "status": "ALLOCATED", "total": "84.00"})
    assert out == {"contact": "<PHONE_1>", "note": "<NAME_1>", "status": "ALLOCATED", "total": "84.00"}
