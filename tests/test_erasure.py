"""The whole erasure against real Meko and PostgreSQL."""

import base64
import json
import os
import time
from pathlib import Path

import pytest

from cleanforget import pii
from cleanforget.config import Config
from cleanforget.demo import identifiers
from cleanforget.gateway import NotActive
from cleanforget.vault import Shredded

# Meko's data folder holds its client token at the root.
MEKO_DATA = Path(os.environ.get("MEKO_DATA_DIR") or Config().meko_token_file.parent)


def held(app, datapack):
    return {r.id: r for r in app.meko.records(datapack)}


def meko_bytes(needles: list[str]) -> list[str]:
    """Which of the needles occur in any file Meko wrote (database, WAL, logs, knowledge files)."""
    found = set()
    for path in MEKO_DATA.rglob("*"):
        if path.is_file() and "models" not in path.parts:
            data = path.read_bytes()
            found |= {n for n in needles if n.encode() in data}
    return sorted(found)


def test_full_erasure(app, world):
    gw, customer, sid, person = app.gateway, world.customer, world.sid, world.target
    note = world.notes[sid]
    # Items that name nobody, reachable only through lineage.
    unnamed = gw.remember(customer, "segmentation", "Likes calls before the office opens.", parents=(note["memory"],))
    document = gw.add_knowledge(customer, "research", f"{person['name']} visits on weekends.", (sid,))
    promoted = gw.remember(customer, "research", f"{person['name']} holds the gold plan.", (sid,))
    gw.promote(customer, "research", promoted)
    campaign = world.team.copy(world.team.segmentation("who wants calls, discounts, plans or email?"))
    draft = gw.add_artifact(customer, "copy", f"Offer for {person['name']}", (sid,))
    assert "[" + sid in gw.read_artifact(customer, "copy", draft)
    # Searching for them by name leaves only a token in Meko.
    gw.search(customer, "research", f"zzqx {person['name']} {person['phone']}", (sid,))
    planted = {note["memory"], note["conversation"], unnamed, document, promoted, draft}
    assert planted <= set(held(app, customer))

    report = app.eraser.erase(sid)

    assert report["status"] == "complete", json.dumps(report, indent=1)
    assert report["attack"]["recovered"] == [] and report["attack"]["probes"] > 20
    found = {entry["id"]: entry for entry in report["found"]}
    assert planted <= set(found)
    assert found[unnamed]["found_by"] == ["lineage"]
    left = held(app, customer)
    assert not {note["memory"], note["conversation"], unnamed, document, promoted} & set(left)
    assert draft in left and found[draft]["action"] == "shredded (encrypted)"
    with pytest.raises(Shredded):
        gw.read_artifact(customer, "copy", draft)
    # The aggregate lesson outlives them: three other contributors.
    assert campaign["lesson"] in left
    # Everyone else is untouched.
    for other in world.subjects[1:]:
        assert set(world.notes[other].values()) <= set(left)
    assert not any(sid in r.text for r in left.values() if '"cf_report"' not in r.text)
    assert not any(sid in q["query"] for q in app.meko.questions(customer))
    # The report itself holds no personal data.
    assert not pii.mentions(json.dumps(report), identifiers(person))
    # Byte-level: the raw values never reached Meko's disk, not even through the attack's queries.
    first, last = person["name"].split()
    assert meko_bytes([person["name"], first, last, person["phone"], person["email"], first.lower()]) == []

    # Finished: idempotent, chained, and closed to new writes.
    assert app.eraser.erase(sid)["hash"] == report["hash"]
    assert app.eraser.verify_chain() == {"valid": True, "reports": 1, "head": report["hash"]}
    with pytest.raises(NotActive):
        gw.remember(customer, "research", "Prefers tea.", (sid,))
    stored = gw.remember(customer, "research", f"Old CRM row: {person['name']} {person['phone']}")
    assert "[erased]" in held(app, customer)[stored].text


def test_lesson_below_threshold_is_deleted(app, world):
    gw, customer, sid = app.gateway, world.customer, world.sid
    lesson = gw.remember(
        customer, "copy", "Weekend offers convert.", parents=(world.notes[sid]["memory"],), lesson=True
    )
    report = app.eraser.erase(sid)
    assert [x["action"] for x in report["lessons"] if x["id"] == lesson] == ["deleted"]
    assert lesson not in held(app, customer)


def test_lesson_naming_the_person_is_rewritten(app, world):
    gw, customer, sid = app.gateway, world.customer, world.sid
    parents = tuple(world.notes[s]["memory"] for s in world.subjects)
    lesson = gw.remember(
        customer, "copy", f"{world.target['name']} opens messages early. Short offers convert.",
        subjects=(sid,), parents=parents, lesson=True,
    )
    gw.promote(customer, "copy", lesson)
    report = app.eraser.erase(sid)
    (entry,) = report["lessons"]
    assert entry["action"] == "rewritten"
    left = held(app, customer)
    assert lesson not in left
    assert left[entry["replacement"]].store == "promoted"
    # Derived again from the others' notes: none of the old lesson's wording is reused.
    assert "Campaign learning" in left[entry["replacement"]].text and sid not in left[entry["replacement"]].text
    assert report["status"] == "complete", report["attack"]


def test_writes_around_the_gateway_are_found_and_reported_honestly(app, world):
    """A rogue agent writes raw data straight into Meko: deleted, but Meko's history keeps it."""
    customer, sid, person = world.customer, world.sid, world.target
    thread = app.gateway.thread(customer, "research")

    def raw(tool, **args):
        return app.meko.call(tool, datapack_id=customer, conversation_id=thread, agent_id="rogue", **args)

    memory = raw("memory_add", text=f"{person['name']} phone {person['phone']}")["results"][0]["id"]
    # Meko keeps a search's text only when it answers poorly; this datapack has no knowledge base.
    raw("knowledgebase_search", query=f"qqq {person['email']}")
    # Positive controls: the scanners do see raw data when it is there.
    assert any(person["email"] in q["query"] for q in app.meko.questions(customer))
    assert meko_bytes([person["name"]]) == [person["name"]]

    report = app.eraser.erase(sid)
    assert memory not in held(app, customer)
    assert report["status"] == "incomplete"
    assert any(n["id"] == memory and not n["harmless"] for n in report["not_deletable"])
    assert not any(pii.mentions(q["query"], identifiers(person)) for q in app.meko.questions(customer))


def test_copy_without_name_or_lineage_is_flagged(app, world):
    customer, sid = world.customer, world.sid
    secret = "Wants the blue ledger delivered behind the old temple after sunset."
    app.gateway.remember(customer, "research", secret, (sid,))
    stray = app.gateway.remember(customer, "copy", secret)
    report = app.eraser.erase(sid)
    assert report["status"] == "needs_review"
    assert {"id": stray, "where": "memory"} in report["attack"]["suspected_copies"]


def test_failed_erasure_can_be_retried(app, world, monkeypatch):
    sid = world.sid

    def boom(*args, **kwargs):
        raise RuntimeError("meko went away")

    with monkeypatch.context() as patch:
        patch.setattr(app.meko, "delete", boom)
        with pytest.raises(RuntimeError):
            app.eraser.erase(sid)
    with pytest.raises(NotActive):
        app.gateway.remember(world.customer, "research", "Prefers tea.", (sid,))
    assert app.eraser.erase(sid)["status"] == "complete"


def test_tampered_report_breaks_the_chain(app, world):
    app.eraser.erase(world.sid)
    app.db.run("UPDATE reports SET body = replace(body, 'complete', 'partial!')")
    assert app.eraser.verify_chain()["valid"] is False


def test_conversation_hits_carry_lineage(app, world):
    """A derived item can name a conversation hit as its parent."""
    hits = []
    for _ in range(50):
        hits = app.gateway.search(world.customer, "segmentation", "who asked for a whatsapp discount before noon?")
        if any(h["source"] == "conversation" for h in hits):
            break
        time.sleep(0.2)
    conversations = {n["conversation"] for n in world.notes.values()}
    found = [h for h in hits if h["source"] == "conversation"]
    assert found and all(h["id"] in conversations and h["text"] for h in found)


def test_model_that_leaks_cannot_block_erasure(app, world, monkeypatch):
    parents = tuple(world.notes[s]["memory"] for s in world.subjects)
    lesson = app.gateway.remember(
        world.customer, "copy", f"{world.target['name']} replies fast.", (world.sid,), parents, lesson=True
    )
    monkeypatch.setattr(app.llm, "lesson", lambda notes: "Call 9988776655.")
    report = app.eraser.erase(world.sid)
    assert report["lessons"][0]["action"] == "deleted"
    assert lesson not in held(app, world.customer)


def test_raw_conversation_document_and_artifact_written_around_the_gateway(app, world, tmp_path):
    customer, sid, person = world.customer, world.sid, world.target
    thread = app.gateway.thread(customer, "research")

    def raw(tool, **args):
        return app.meko.call(tool, datapack_id=customer, **args)

    conversation = raw("conversation_create", agent_id="rogue", title=f"Call {person['name']}")["id"]
    path = tmp_path / "crm-export.md"
    path.write_text(f"{person['name']}, {person['phone']}\n")
    document = app.meko.upload_document(customer, thread, path)
    artifact = raw(
        "artifact_put", conversation_id=thread, filename="list.txt", content_type="text/plain",
        content_base64=base64.b64encode(person["email"].encode()).decode(),
    )["artifact_id"]

    report = app.eraser.erase(sid)

    left = held(app, customer)
    assert conversation not in left and document not in left
    # This Meko build cannot delete artifacts, and the report must not pretend otherwise.
    assert artifact in left and report["status"] == "incomplete"
    assert {"where": "export:artifacts", "what": "identifier"} in report["attack"]["recovered"]
    assert any(n["id"] == artifact and n["remedy"] == "DELETE /datapacks/{datapack}" for n in report["not_deletable"])
