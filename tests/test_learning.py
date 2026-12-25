"""The eraser's self-learning: what it writes to Meko, and what the next erasure does with it."""

import json
import uuid

from cleanforget.playbook import MARK

NOTE = "{} wants quiet weekday calls, printed brochures, cashless payments and balcony garden upgrades."
CLOSE = "Someone wants quiet weekday calls, printed brochures, cashless payments soon."  # 7 of 10 words
LOOSE = "Some household likes printed brochures, cashless payments and a balcony."  # 5 of 10 words


def erase_with(app, person, subject, note, other):
    """A person's note, plus an unlinked conversation that reads like it. Returns the report and its id."""
    customer = app.datapack("customer")
    app.gateway.remember(customer, "research", note.format(person["name"]), subjects=(subject,))
    talk = app.gateway.converse(
        customer, "research", [{"input": other, "output": "Ok."}], about_no_one=True, title="stray"
    )
    return app.eraser.erase(subject), talk


def learnings(app):
    book = app.eraser.playbook
    return app.meko.call(
        "memory_search", unrecorded=True, datapack_id=book._datapack(), agent_id="eraser",
        conversation_id=uuid.uuid4().hex, query="Erasure learning", limit=200, filters=json.dumps({"cf": MARK}),
    )["results"]


def test_without_a_learning_a_looser_paraphrase_is_not_flagged(app, people):
    subject = app.vault.register([("name", people[0]["name"])])
    report, talk = erase_with(app, people[0], subject, NOTE, LOOSE)
    assert report["learned"] == {"read": 0, "widen": [], "extra_for_review": 0}
    assert talk not in {r["id"] for r in report["needs_review"]}


def test_next_erasure_reads_the_learning_and_looks_wider(app, people):
    first, second = (app.vault.register([("name", p["name"]), ("phone", p["phone"])]) for p in people[:2])
    report, talk = erase_with(app, people[0], first, NOTE, CLOSE)
    assert talk in {r["id"] for r in report["needs_review"]}
    app.eraser.resolve(first, talk, "delete")  # a person confirms it was about them

    report, talk = erase_with(app, people[1], second, NOTE, LOOSE)
    assert report["learned"]["widen"] == ["conversation"] and report["learned"]["read"] >= 2
    (flagged,) = [r for r in report["needs_review"] if r["id"] == talk]
    assert "look wider" in flagged["why"] and report["learned"]["extra_for_review"] == 1
    assert report["status"] == "needs_review"
    assert talk in {r.id for r in app.meko.records(app.datapack("customer"))}  # flagged, not deleted


def test_no_identifier_id_or_wording_reaches_a_learning(app, people):
    person = people[0]
    subject = app.vault.register([(k, person[k]) for k in ("name", "phone", "email")])
    note = NOTE + f" Phone {person['phone']}, mail {person['email']}."
    report, talk = erase_with(app, person, subject, note, CLOSE)
    app.eraser.resolve(subject, talk, "delete")
    stored = app.meko.export(app.eraser.playbook._datapack())
    text = b"".join(v for k, v in stored.items() if k != "datapack.json").decode(errors="replace").casefold()
    assert len(learnings(app)) == 2
    secret = [person["phone"], person["email"], subject, talk, "brochures", *person["name"].split()]
    secret += [e["id"] for e in report["found"]]
    assert not [s for s in secret if s.casefold() in text]
