"""Regressions for the second judge review: a readable artifact reported as shredded, one customer's
erasure deleting another's records, and what the sweep and the detector let past."""

import base64

import pytest
from fastapi.testclient import TestClient

from cleanforget import pii
from cleanforget.api import create_app
from cleanforget.gateway import LeakError
from cleanforget.vault import Shredded


@pytest.fixture
def dp(app):
    return app.datapack("customer")


def person(app, name, **more):
    return app.vault.register([("name", name), *more.items()])


def held(app, datapack):
    return {r.id: r for r in app.gateway.records(datapack)}


def action(report, item):
    return next(f["action"] for f in report["found"] if f["id"] == item)


def unreadable(app, datapack, artifact):
    with pytest.raises(Shredded):
        app.gateway.read_artifact(datapack, "copy", artifact)


# -- an artifact is shredded only when its key is destroyed ----------------------------------------


@pytest.mark.parametrize("generations", [1, 3])
def test_attribution_after_writing_shreds_the_artifact(app, dp, generations):
    a, b = person(app, "Asha Verma"), person(app, "Bunty Sareen")
    first = app.gateway.remember(dp, "research", "Asha Verma likes morning calls", (a,))
    second = app.gateway.remember(dp, "research", "Gatefour has dialysis on Tuesdays")  # undeclared
    art = app.gateway.add_artifact(dp, "copy", "Plan: dialysis on Tuesdays", parents=(first, second))
    chain = [art]
    for n in range(generations - 1):
        chain.append(app.gateway.add_artifact(dp, "copy", f"Follow up {n}: dialysis", parents=(chain[-1],)))
    app.gateway.attribute(dp, "copy", second, (b,))
    report = app.eraser.erase(b)
    assert report["status"] == "complete", report["needs_review"]
    for item in chain:
        assert action(report, item) == "shredded (encrypted)"
        unreadable(app, dp, item)


def test_artifact_attributed_to_someone_else_stays_readable_until_they_go(app, dp):
    a, b = person(app, "Asha Verma"), person(app, "Bunty Sareen")
    art = app.gateway.add_artifact(dp, "copy", "Offer for Asha Verma", (a,))
    app.gateway.attribute(dp, "copy", art, (b,))
    assert a in app.gateway.read_artifact(dp, "copy", art)
    report = app.eraser.erase(b)
    assert action(report, art) == "shredded (encrypted)"
    unreadable(app, dp, art)


def test_artifact_about_no_one_attributed_later(app, dp):
    a = person(app, "Asha Verma")
    art = app.gateway.add_artifact(dp, "copy", "Customer at gate four has dialysis", about_no_one=True)
    app.gateway.attribute(dp, "copy", art, (a,))
    assert app.eraser.erase(a)["status"] == "complete"
    unreadable(app, dp, art)


def test_raw_ciphertext_lookalike_is_never_called_shredded(app, dp):
    a = person(app, "Asha Verma", phone="9812300077")
    raw = app.meko.call(
        "artifact_put", datapack_id=dp, agent_id="rogue", conversation_id=app.gateway.thread(dp, "research"),
        filename="x.txt", content_type="text/plain",
        content_base64=base64.b64encode(b"CFENC1: Asha Verma 9812300077").decode(),
    )["artifact_id"]
    report = app.eraser.erase(a)
    assert report["status"] == "incomplete" and action(report, raw) == "not deletable"


# -- an address or id alone does not delete someone else's record ----------------------------------


@pytest.mark.parametrize(
    ("kind", "value", "theirs"),
    [
        ("address", "14 Lake View Road", "Rohan Verma at 14 Lake View Rd wants the family health plan"),
        ("id", "CUST2026A", "Rohan Verma quoted CUST2026A when paying"),
    ],
)
def test_shared_address_or_id_does_not_delete_others(app, dp, kind, value, theirs):
    a = person(app, "Asha Verma", **{kind: value})
    b = person(app, "Rohan Verma")
    note = app.gateway.remember(dp, "research", theirs, (b,))
    nobody = app.gateway.remember(dp, "research", f"The stall near {value} opens at nine", about_no_one=True)
    art = app.gateway.add_artifact(dp, "copy", f"Leaflet for {value}", (b,))
    for record in held(app, dp).values():
        assert a not in record.text  # one person's token is not written into another's note
    report = app.eraser.erase(a)
    assert {note, nobody, art} <= set(held(app, dp))
    assert not [f for f in report["found"] if f["id"] in {note, nobody, art}]
    assert report["status"] == "needs_review"
    assert {note, nobody, art} <= {r["id"] for r in report["needs_review"]}
    assert "[erased]" not in app.gateway.read_artifact(dp, "copy", art)


def test_history_written_before_registration_is_reviewed_not_deleted(app, dp):
    b = person(app, "Rohan Verma")
    paid = app.gateway.remember(dp, "research", "Rohan Verma paid at 7 Park Street", (b,))
    a = person(app, "Asha Verma", address="7 Park Street")
    report = app.eraser.erase(a)
    assert paid in held(app, dp) and report["status"] == "needs_review"
    assert paid in {r["id"] for r in report["needs_review"]}


def test_own_and_undeclared_records_still_go(app, dp):
    a = person(app, "Asha Verma", address="14 Lake View Road")
    own = app.gateway.remember(dp, "research", "Deliver to 14 Lake View Road", (a,))
    undeclared = app.gateway.remember(dp, "research", "Parcel for 14 Lake View Rd is late")
    report = app.eraser.erase(a)
    assert report["status"] == "complete"
    assert not {own, undeclared} & set(held(app, dp))


def test_family_with_one_surname(app, dp):
    a = person(app, "Asha Verma", address="14 Lake View Road")
    b = person(app, "Rohan Verma", address="14 Lake View Road")
    theirs = app.gateway.remember(dp, "research", "Rohan Verma of 14 Lake View Road wants cover", (b,))
    other = app.gateway.remember(dp, "research", "The Verma household likes evenings", about_no_one=True)
    report = app.eraser.erase(a)
    assert {theirs, other} <= set(held(app, dp)) and report["status"] == "needs_review"


@pytest.mark.parametrize(
    "identifier",
    [("address", "Park Street"), ("address", "Bangalore 560001"), ("id", "2026"), ("id", "platinum")],
)
def test_vague_addresses_and_ids_are_refused(app, identifier):
    with pytest.raises(ValueError):
        app.vault.register([identifier])


# -- a person settles what was sent to review ------------------------------------------------------


@pytest.mark.parametrize("decision", ["keep", "delete"])
def test_review_closes_the_report(app, dp, decision):
    a = person(app, "Asha Verma", address="14 Lake View Road")
    b = person(app, "Rohan Verma")
    note = app.gateway.remember(dp, "research", "Rohan Verma at 14 Lake View Rd asked for cover", (b,))
    art = app.gateway.add_artifact(dp, "copy", "Leaflet for 14 Lake View Road", (b,))
    first = app.eraser.erase(a)
    api = create_app(app)
    client = TestClient(api, headers={"Authorization": f"Bearer {api.state.token}"})
    for item in (note, art):
        reply = client.post(f"/erasures/{a}/review", json={"item_id": item, "decision": decision})
        assert reply.status_code == 200, reply.text
    report = app.eraser.report(a)
    assert report["status"] == "complete" and report["hash"] != first["hash"]
    assert [r["decision"] for r in report["reviews"]] == [decision, decision]
    assert app.eraser.verify_chain() == {"valid": True, "reports": 3, "head": report["hash"]}
    assert (note in held(app, dp)) == (decision == "keep")
    if decision == "delete":
        unreadable(app, dp, art)
    assert client.post(f"/erasures/{a}/review", json={"item_id": note, "decision": "keep"}).status_code == 400


# -- the sweep covers conversations and artifacts --------------------------------------------------


def test_paraphrase_in_a_conversation_or_artifact_is_sent_to_review(app, dp):
    a = person(app, "Asha Verma")
    app.gateway.remember(dp, "research", "Takes insulin injections every evening before dinner", (a,))
    words = "Somebody takes insulin injections each evening, before their dinner"
    talk = app.gateway.converse(dp, "copy", [{"input": words, "output": "Noted."}], about_no_one=True)
    art = app.gateway.add_artifact(dp, "copy", words, about_no_one=True)
    report = app.eraser.erase(a)
    assert report["status"] == "needs_review"
    assert {talk, art} <= {r["id"] for r in report["needs_review"]}


# -- spoken email addresses and handles without dots -----------------------------------------------


@pytest.mark.parametrize(
    "text",
    ["reach them on meena dot s84 at example dot com", "meena.s84 (at) example (dot) com wrote"],
)
def test_spoken_emails(app, dp, text):
    sid = app.vault.register([("email", "meena.s84@example.com")])
    safe, found, _ = app.gateway.redact(text)
    assert found == {sid} and "meena" not in safe.casefold()
    assert pii.strength(text, [("email", "meena.s84@example.com")]) == "strong"


@pytest.mark.parametrize("text", ["Meena S84 posted a review", "meenas84 posted a review"])
def test_bare_handles_are_hidden_and_reviewed(app, dp, text):
    sid = app.vault.register([("email", "meena.s84@example.com")])
    safe, found, weak = app.gateway.redact(text)
    assert "meena" not in safe.casefold() and found == set() and weak == {sid}
    assert app.gateway.redact(text, (sid,))[1] == {sid}  # declared as theirs: their token
    assert pii.strength(text, [("email", "meena.s84@example.com")]) == "weak"


def test_unregistered_spoken_email_is_refused_and_a_web_address_is_not(app):
    with pytest.raises(LeakError):
        app.gateway.redact("write to tarun dot bose at example dot com")
    assert app.gateway.redact("Shop at example.com today")[0] == "Shop at example.com today"


def test_namesake_is_not_the_name_like_mailbox(app):
    assert pii.strength("John Smith rang", [("email", "john.smith@example.com")]) is None


def test_name_run_into_a_number(app, dp):
    sid = person(app, "Siobhan O'Brien-Nair")
    with pytest.raises(LeakError):
        app.gateway.remember(dp, "research", "SiobhanOBrienNair99 left a comment", (sid,))


def test_deleting_at_review_takes_what_was_made_from_it(app, dp):
    """An undeclared note with a draft made from it, judged at review to be about them."""
    a = person(app, "Asha Verma")
    note = app.gateway.remember(dp, "research", "Gatefour has dialysis on Tuesdays")
    art = app.gateway.add_artifact(dp, "copy", "Plan: dialysis on Tuesdays", parents=(note,))
    child = app.gateway.remember(dp, "copy", "Call gatefour on Wednesdays", parents=(note,))
    assert app.eraser.erase(a)["status"] == "needs_review"
    report = app.eraser.resolve(a, note, "delete")
    unreadable(app, dp, art)
    assert report["status"] == "needs_review" and [r["id"] for r in report["needs_review"]] == [child]
    assert app.eraser.resolve(a, child, "delete")["status"] == "complete"
    assert not {note, child} & set(held(app, dp))


def test_cross_datapack_chain_and_shared_address(app, dp):
    a = person(app, "Asha Verma", address="14 Lake View Road")
    b = person(app, "Rohan Verma", address="14 Lake View Road")
    brand = app.datapack("brand")
    mine = app.gateway.remember(dp, "research", "Asha Verma of 14 Lake View Road likes mornings", (a,))
    talk = app.gateway.converse(dp, "copy", [{"input": "plan", "output": "morning"}], parents=(mine,))
    art = app.gateway.add_artifact(brand, "copy", "Morning leaflet", parents=(talk,))
    theirs = app.gateway.remember(dp, "research", "Deliver to 14 Lake View Road", (b,))
    report = app.eraser.erase(a)
    unreadable(app, brand, art)
    assert action(report, art) == "shredded (encrypted)"
    assert theirs in held(app, dp) and mine not in held(app, dp)


def test_plain_sentences_are_not_emails(app):
    for text in ("Look at the dot in the corner", "Shop at example.com today"):
        assert app.gateway.redact(text)[0] == text


def test_shared_address_in_a_note_derived_from_one_of_them(app, dp):
    a = person(app, "Asha Verma", address="14 Lake View Road")
    b = person(app, "Rohan Verma", address="14 Lake View Road")
    note = app.gateway.remember(dp, "research", "Rohan Verma asked for cover", (b,))
    talk = app.gateway.converse(dp, "research", [{"input": "ship to 14 Lake View Rd", "output": "ok"}], parents=(note,))
    assert a not in held(app, dp)[talk].text and b in held(app, dp)[talk].text
    app.eraser.erase(a)
    assert {note, talk} <= set(held(app, dp))
