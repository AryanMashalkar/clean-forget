"""The redaction layer, including the ways people try to slip past it."""

import pytest

from cleanforget.gateway import LeakError

NAME, PHONE, EMAIL = "Ravikant Moharil", "9823012345", "ravikant.m@example.com"


@pytest.fixture
def sid(app):
    return app.vault.register([("name", NAME), ("phone", PHONE), ("email", EMAIL)])


@pytest.mark.parametrize(
    "text",
    [
        f"{NAME} called",
        "RAVIKANT   moharil called",
        "Ravikant-Moharil's order",
        "Ravikant called",
        "moharil called",
        "Ravi\u200bkant Moharil called",
        "R\u0430vikant Moh\u0430ril called",  # Cyrillic a
        "reach him on +91 98230-12345",
        "reach him on 098230 12345",
        f"mail {EMAIL.upper()}",
    ],
)
def test_variants_become_tokens(app, sid, text):
    safe, found = app.gateway.redact(text)
    assert found == {sid}
    assert "ravikant" not in safe.lower() and "moharil" not in safe.lower() and "12345" not in safe


@pytest.mark.parametrize(
    "text",
    [
        "R a v i k a n t  M o h a r i l called",
        "R a v i k a n t called",
        "M.o.h.a.r.i.l called",
        "new number 9988776655",
        "Aadhaar 1234 5678 9012",
        "PAN ABCDE1234F",
        "write to someone.else@example.org",
        "someone (at) example",
        "number is nine eight two three zero one",
        "Mr. Kulkarni complained",
        "my name is Sunita",
    ],
)
def test_suspicious_text_is_refused_without_quoting_it(app, sid, text):
    with pytest.raises(LeakError) as error:
        app.gateway.redact(text)
    assert text not in str(error.value)


def test_plain_text_and_dates_pass(app, sid):
    text = "Festival offer on 2026-12-25 for 1,00,000 rupees."
    assert app.gateway.redact(text) == (text, set())


def test_shared_first_name_needs_a_subject(app, sid):
    other = app.vault.register([("name", "Ravikant Bhide")])
    with pytest.raises(LeakError):
        app.gateway.redact("Ravikant called")
    assert app.gateway.redact("Ravikant called", (other,))[1] == {other}


def test_keys_are_destroyed_and_erased_values_are_suppressed(app, sid):
    safe, _ = app.gateway.redact(f"Call {NAME}")
    assert app.gateway.reveal(safe) == f"Call {NAME}"
    app.vault.shred(sid)
    assert app.gateway.reveal(safe) == "Call [erased]"
    assert app.db.all("SELECT * FROM identifiers") == []
    again, found = app.gateway.redact(f"{NAME}, {PHONE}, {EMAIL}, also Ravikant")
    assert found == set()
    assert again.count("[erased]") == 4 and "Ravikant" not in again


def test_identifiers_are_not_stored_in_clear(app, sid):
    dump = str(app.db.all("SELECT * FROM identifiers")) + str(app.db.all("SELECT * FROM subjects"))
    assert NAME not in dump and PHONE not in dump
