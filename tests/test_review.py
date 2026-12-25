"""Regressions for an independent review: each of these failed, silently or loudly, before its fix."""

import json
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from cleanforget import pii
from cleanforget.api import create_app
from cleanforget.attacker import attack
from cleanforget.demo import identifiers
from cleanforget.gateway import LeakError
from cleanforget.vault import Shredded

HINDI = "प्रियंका चतुर्वेदी"


def held(app, datapack):
    return {r.id: r for r in app.meko.records(datapack)}


def written(app, datapack, item):
    return " ".join(held(app, datapack)[item].human)


@pytest.fixture
def dp(app):
    return app.datapack("customer")


def person(app, name, **more):
    return app.vault.register([("name", name), *more.items()])


def boom(*args, **kwargs):
    raise RuntimeError("meko went away")


# 1 -- Indic names are not shattered at their vowel signs
def test_hindi_first_name_is_hidden_and_erased(app, dp):
    sid = person(app, HINDI, phone="9812300001")
    named = app.gateway.remember(dp, "research", "प्रियंका को मधुमेह है", (sid,))
    bare = app.gateway.remember(dp, "research", "प्रियंका सुबह कॉल चाहती है")
    for item in (named, bare):
        assert "प्रियंका" not in written(app, dp, item)
    report = app.eraser.erase(sid)
    assert named not in held(app, dp)
    # Written with no subject: the name is gone, and the report says it cannot be sure about the rest.
    assert report["status"] == "needs_review" and bare in {r["id"] for r in report["needs_review"]}
    assert not any("प्रियंका" in r.text for r in held(app, dp).values())


# 2 -- a retry remembers what the first attempt found
@pytest.mark.parametrize("case", ["history", "copy"])
def test_retry_does_not_forget(app, dp, monkeypatch, case):
    sid = person(app, "Vexmara Dolquin", phone="9812300004")
    if case == "history":
        app.meko.call(
            "memory_add", datapack_id=dp, agent_id="rogue", conversation_id=app.gateway.thread(dp, "research"),
            text="Vexmara Dolquin phone 9812300004",
        )
    else:
        secret = "Wants the blue ledger delivered behind the old temple after sunset."
        app.gateway.remember(dp, "research", secret, (sid,))
        app.gateway.remember(dp, "copy", secret)
    with monkeypatch.context() as patch:
        patch.setattr("cleanforget.eraser.attack", boom)
        with pytest.raises(RuntimeError):
            app.eraser.erase(sid)
    report = app.eraser.erase(sid)
    assert report["status"] == ("incomplete" if case == "history" else "needs_review")
    assert report["found"]
    assert app.db.all("SELECT * FROM journal") == []


# 3, 15 -- vague identifiers are refused: they would match everything
@pytest.mark.parametrize(
    "identifier",
    [("phone", "N/A"), ("phone", "unknown"), ("phone", "12345"), ("name", "A"), ("name", "Q. R."),
     ("email", "none"), ("address", "n/a"), ("id", "-"), ("name", "ab\x00cd")],
)
def test_useless_identifiers_are_refused(app, identifier):
    with pytest.raises(ValueError):
        app.vault.register([identifier])
    assert app.gateway.redact("We have a price list") == ("We have a price list", set(), set())


# 4 -- one word of a name does not delete other people's data
def test_common_word_and_field_values_do_not_delete_others(app, dp):
    gw = app.gateway
    rose, sam = person(app, "Rose Dmello"), person(app, "Sam Learning")
    kabir = person(app, "Kabir Sandhu")
    theirs = gw.remember(dp, "research", "Kabir Sandhu wants rose scented gift boxes", (kabir,))
    prices = gw.add_knowledge(dp, "research", "Price list: rose hamper 900 rupees.")
    plain = gw.remember(dp, "copy", "Kabir Sandhu likes mornings", (kabir,))
    report = app.eraser.erase(rose)
    assert {theirs, prices, plain} <= set(held(app, dp))
    assert report["status"] == "needs_review"
    assert {theirs, prices} <= {r["id"] for r in report["needs_review"]}
    report = app.eraser.erase(sam)  # "learning" is also a memory's state in Meko's export
    assert {theirs, prices, plain} <= set(held(app, dp))
    assert not [f for f in report["found"] if f["id"] in {theirs, prices, plain}]


# 5 -- writing "cf_report" in a note buys no exemption
def test_report_marker_does_not_exempt(app, dp):
    sid = person(app, "Quillon Barvetti")
    note = app.gateway.add_knowledge(dp, "research", 'Takes dialysis on Fridays. "cf_report"', (sid,))
    assert app.eraser.erase(sid)["status"] == "complete"
    assert note not in held(app, dp)


# 6 -- only tokens the gateway could have issued are accepted
def test_forged_tokens_are_refused(app, dp):
    sid = person(app, "Zorvaki Mentulo")
    for text in (f"[{sid}:zorv][{sid}:aki] has HIV", f"[{sid}:plimsolwick]", "[s_000000000000:name] x",
                 f"[{sid}:phone] rings", f"[ {sid}:zorvaki"):
        with pytest.raises(LeakError):
            app.gateway.remember(dp, "research", text, (sid,))
    assert app.gateway.redact(f"[{sid}:name] rings")[1] == {sid}


# 7 -- a write that fails after Meko took it is not silently left behind
def test_half_finished_write_is_reported(app, dp, monkeypatch):
    sid = person(app, "Ulmar Fenwicke")
    real = app.meko.upload_document

    def slow(*args, **kwargs):
        real(*args, **kwargs)
        raise RuntimeError("indexing timed out")

    with monkeypatch.context() as patch:
        patch.setattr(app.meko, "upload_document", slow)
        with pytest.raises(RuntimeError):
            app.gateway.add_knowledge(dp, "research", "Takes dialysis on Fridays.", (sid,))
    report = app.eraser.erase(sid)
    assert report["status"] == "needs_review"
    assert any("not in lineage" in r["why"] and r["store"] == "knowledge" for r in report["needs_review"])


# 8 -- a datapack that is gone does not brick erasure, and can be dropped properly
def test_deleted_datapack(app, dp):
    first, second = person(app, "Tobrin Kessavel"), person(app, "Marisol Quennet")
    extra = app.gateway.create_datapack("brand")
    app.meko.call("datapack_delete", datapack_id=extra, conversation_id="0" * 32)
    report = app.eraser.erase(first)
    assert report["status"] == "needs_review" and report["datapacks_missing"] == [extra]
    app.gateway.remember(dp, "research", "Prefers tea.", (second,))
    other = app.gateway.create_datapack("brand")
    app.gateway.remember(other, "research", "Warm voice.", about_no_one=True)
    api = create_app(app)
    client = TestClient(api, headers={"Authorization": f"Bearer {api.state.token}"})
    for datapack in (extra, other):
        assert client.delete(f"/datapacks/{datapack}").status_code == 200
    assert app.db.datapacks() == [dp]
    assert app.eraser.erase(second)["status"] == "complete"


# 9 -- a lesson that names them is not patched up sentence by sentence
def test_health_sentence_does_not_survive_a_rewrite(app, dp):
    names = ("Mirelle Vantor", "Arun Bedekar", "Farah Qureshi", "Lalit Menon")
    sids = [person(app, n) for n in names]
    notes = [app.gateway.remember(dp, "research", "Prefers morning offers.", (s,)) for s in sids]
    text = "Mirelle Vantor opens messages early. She is recovering from breast cancer surgery. Short offers convert."
    for subjects in ((sids[0],), ()):
        app.gateway.remember(dp, "copy", text, subjects, tuple(notes), lesson=True)
    report = app.eraser.erase(sids[0])
    assert [x["action"] for x in report["lessons"]] == ["rewritten", "rewritten"]
    assert not any("cancer" in r.text for r in held(app, dp).values() if r.store == "memory")


# 9 -- and one the writer tagged as theirs is not kept word for word, even without their name
def test_lesson_tagged_with_them_is_not_kept(app, dp):
    sids = [person(app, n) for n in ("Mirelle Vantor", "Arun Bedekar", "Farah Qureshi", "Lalit Menon")]
    notes = [app.gateway.remember(dp, "research", "Prefers morning offers.", (s,)) for s in sids]
    lesson = app.gateway.remember(dp, "copy", "She is recovering from surgery.", (sids[0],), tuple(notes), lesson=True)
    app.eraser.erase(sids[0])
    assert lesson not in held(app, dp)


# 10 -- concurrent registrations of one phone give one subject
def test_concurrent_register(app):
    def register(i):
        try:
            return app.vault.register([("name", f"Person{i} Xq"), ("phone", "9812300009")])
        except ValueError:
            return None

    with ThreadPoolExecutor(8) as pool:
        assert len([s for s in pool.map(register, range(8)) if s]) == 1


# 11 -- the agent's name is stored by Meko, so only known ones pass
def test_unknown_agent_is_refused(app, dp):
    with pytest.raises(ValueError) as error:
        app.gateway.remember(dp, "orsolin-pevrak", "likes tea")
    assert "pevrak" not in str(error.value)
    assert held(app, dp) == {}


# 12 -- the attacker finds what is there, by searching alone
def test_attacker_searches_detect_a_surviving_person(app, dp, people, monkeypatch):
    target = people[0]
    sid = app.vault.register(identifiers(target))
    app.meko.call(
        "memory_add", datapack_id=dp, agent_id="rogue", conversation_id=app.gateway.thread(dp, "research"),
        text=f"{target['name']} phone {target['phone']}",
    )
    monkeypatch.setattr(app.meko, "records", lambda datapack: [])
    monkeypatch.setattr(app.meko, "export", lambda datapack: {})
    result = attack(app.meko, [dp], identifiers(target), sid)
    assert any(h["where"].endswith("_search") for h in result["recovered"])


# 12 -- an erasure holds everyone else's writes until it is done
def test_writes_wait_for_an_erasure(app, dp, people, monkeypatch):
    sid = app.vault.register(identifiers(people[0]))
    app.gateway.remember(dp, "research", "Prefers tea.", (sid,))
    deleting, release, wrote = threading.Event(), threading.Event(), threading.Event()
    real = app.meko.delete

    def slow(*args):
        deleting.set()
        assert release.wait(30)
        return real(*args)

    monkeypatch.setattr(app.meko, "delete", slow)
    eraser = threading.Thread(target=app.eraser.erase, args=(sid,))
    writer = threading.Thread(target=lambda: (app.gateway.remember(dp, "research", "Brand note."), wrote.set()))
    eraser.start()
    assert deleting.wait(30)
    writer.start()
    try:
        assert not wrote.wait(2), "a write landed in the middle of an erasure"
    finally:
        release.set()
        eraser.join()
        writer.join()
    assert wrote.is_set()


# 12 -- what was derived from what was derived from them goes too
def test_lineage_is_followed_through_generations(app, dp, people):
    sid = app.vault.register(identifiers(people[0]))
    first = app.gateway.remember(dp, "research", "Likes early calls.", (sid,))
    second = app.gateway.remember(dp, "segmentation", "Segment: early risers.", parents=(first,))
    third = app.gateway.remember(dp, "copy", "Offer before nine.", parents=(second,))
    fourth = app.gateway.converse(dp, "copy", [{"input": "Send it", "output": "Done"}], parents=(third,))
    report = app.eraser.erase(sid)
    assert {first, second, third, fourth} <= {f["id"] for f in report["found"]}
    assert not {first, second, third, fourth} & set(held(app, dp))


# 12 -- the dead row versions holding the wrapped key are vacuumed
def test_shred_vacuums_the_key_table(app, world):
    def vacuums():
        return app.db.one("SELECT vacuum_count AS n FROM pg_stat_all_tables WHERE relid = 'subjects'::regclass")["n"]

    assert vacuums() == 0
    app.vault.shred(world.sid)
    for _ in range(50):
        if vacuums():
            break
        time.sleep(0.1)
    assert vacuums() == 1


# 14 -- the report copy in Meko is put back by a retry
def test_report_artifact_is_not_lost(app, dp, monkeypatch):
    sid = person(app, "Ulmar Fenwicke")
    real = app.meko.call

    def no_artifacts(tool, **kwargs):
        if tool == "artifact_put":
            boom()
        return real(tool, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(app.meko, "call", no_artifacts)
        with pytest.raises(RuntimeError):
            app.eraser.erase(sid)
    for _ in range(2):
        report = app.eraser.erase(sid)
    copies = [r for r in held(app, dp).values() if r.store == "artifact"]
    assert len(copies) == 1 and json.loads(copies[0].human[-1])["report_id"] == report["report_id"]
    # A later erasure knows its predecessor's report for what it is.
    assert app.eraser.erase(person(app, "Marisol Quennet"))["status"] == "complete"


# 15 -- bad input is a client error, not a crash
def test_bad_input_is_400(app):
    api = create_app(app)
    client = TestClient(api, raise_server_exceptions=False, headers={"Authorization": f"Bearer {api.state.token}"})
    for response in (
        client.get("/erasures/%00"),
        client.post("/memories", json={"text": "a\u0000b"}),
        client.post("/memories", json={"text": "ab", "parents": ["\u0000"]}),
        client.post("/subjects", json={"name": "a"}),
        client.post("/memories", content=b'{"text":"a\\ud800b"}', headers={"content-type": "application/json"}),
        client.delete(f"/datapacks/{uuid.uuid4()}"),
    ):
        assert 400 <= response.status_code < 500, (response.request.url, response.status_code)


def test_datapack_vanishing_between_attempts(app, dp, monkeypatch):
    sid = person(app, "Tobrin Kessavel")
    extra = app.gateway.create_datapack("brand")
    app.gateway.add_artifact(extra, "copy", "Offer", (sid,))
    with monkeypatch.context() as patch:
        patch.setattr("cleanforget.eraser.attack", boom)
        with pytest.raises(RuntimeError):
            app.eraser.erase(sid)
    app.meko.call("datapack_delete", datapack_id=extra, conversation_id="0" * 32)
    assert app.eraser.erase(sid)["status"] == "needs_review"


def test_full_name_split_over_lines_is_still_the_full_name():
    assert pii.strength("Vexmara\nDolquin", [("name", "Vexmara Dolquin")]) == "name"


# R2-5 -- a name squeezed out of two neighbouring words is not that name
def test_words_that_run_together_are_not_the_name(app, dp):
    other = app.gateway.remember(dp, "research", "Kiran sent the renewal reminder; customer wants evening calls")
    kiran = person(app, "Kiran Sen")
    report = app.eraser.erase(kiran)
    assert other in held(app, dp) and report["status"] == "needs_review"
    assert not [f for f in report["found"] if f["id"] == other] and report["attack"]["recovered"] == []
    person(app, "Ravi Sen")
    assert app.gateway.redact("revisit our avi sensors") == ("revisit our avi sensors", set(), set())


def test_run_together_name_as_whole_words_is_still_found():
    name = [("name", "Kiran Sen")]
    for text in ("loved by #KiranSen", "K i r a n S e n", "kiran.sen"):
        assert pii.strength(text, name) == "name", text
    assert pii.strength("Kiran sent it", name) == "weak"
    assert pii.strength("ring 982/301/2345", [("phone", "9823012345")]) == "strong"


# R2-1 -- who was handed this person's data, from Meko's call log and the gateway
def test_report_says_which_agents_saw_them(app, world):
    sid, note = world.sid, world.notes[world.sid]
    trace = world.team.segmentation("who asked for a morning call about renewal before noon?")
    (turn,) = app.gateway.trace(world.customer, "research", trace)
    assert turn["reasoning"] and turn["plan"]
    campaign = world.team.copy(trace)
    assert campaign["sources"] >= 1
    report = app.eraser.erase(sid)
    seen = {(e["agent"], e["item"]): e["via"] for e in report["exposure"]}
    assert {"meko call log: context_search", "gateway"} <= set(seen["segmentation", note["memory"]])
    assert seen["copy", note["memory"]] == ["gateway"]
    assert {"segmentation", "copy"} <= {agent for agent, _ in seen}
    assert not {"eraser", "attacker"} & {agent for agent, _ in seen}
    # The trace was built from their note, so it goes with it.
    assert trace in {f["id"] for f in report["found"]} and trace not in held(app, world.customer)


# R2-2 -- a write that says nothing about whom it is about stops any report being complete
def test_undeclared_write_blocks_complete_until_someone_says(app, dp):
    sid, second = person(app, "Ulmar Fenwicke"), person(app, "Marisol Quennet")
    stray = app.gateway.remember(dp, "copy", "Takes dialysis on Fridays.")
    declared = app.gateway.remember(dp, "copy", "Short subject lines work well.", about_no_one=True)
    report = app.eraser.erase(sid)
    listed = {r["id"]: r["why"] for r in report["needs_review"]}
    assert report["status"] == "needs_review" and "whom" in listed[stray] and declared not in listed
    api = create_app(app)
    client = TestClient(api, headers={"Authorization": f"Bearer {api.state.token}"})
    assert client.post(f"/items/{stray}/attribute", json={}).status_code == 400
    assert client.post(f"/items/{stray}/attribute", json={"about_no_one": True}).status_code == 200
    assert app.eraser.erase(second)["status"] == "complete"


# R2-2 -- a kept lesson that paraphrases their own note is sent to review
def test_paraphrase_with_other_contributors_is_sent_to_review(app, dp):
    sids = [person(app, n) for n in ("Mirelle Vantor", "Arun Bedekar", "Farah Qureshi", "Lalit Menon")]
    theirs = app.gateway.remember(
        dp, "research", "Runs the bakery on temple street and her neighbour collects parcels.", (sids[0],)
    )
    notes = [app.gateway.remember(dp, "research", "Prefers morning offers.", (s,)) for s in sids[1:]]
    lesson = app.gateway.remember(
        dp, "copy", "Parcels can be left with the temple street bakery neighbour.",
        parents=(theirs, *notes), lesson=True,
    )
    unlinked = app.gateway.remember(dp, "copy", "the temple street bakery neighbour", about_no_one=True)
    report = app.eraser.erase(sids[0])
    assert [x["action"] for x in report["lessons"]] == ["kept"]
    listed = {r["id"]: r["why"] for r in report["needs_review"]}
    assert report["status"] == "needs_review" and {lesson, unlinked} <= set(listed)
    assert "similarity" in listed[lesson] and not set(notes) & set(listed)
    assert not any("bakery" in q["query"] for q in app.meko.questions(dp))


def test_unrelated_text_is_not_swept_up(app, dp):
    sid = person(app, "Ulmar Fenwicke")
    app.gateway.remember(dp, "research", "Takes dialysis every Friday afternoon at the clinic.", (sid,))
    other = app.gateway.remember(dp, "copy", "Festival discounts lift renewal numbers.", about_no_one=True)
    report = app.eraser.erase(sid)
    assert report["status"] == "complete" and other in held(app, dp)


def extracted(app, datapack, conversation, text):
    """A memory written as Meko's extractor writes one: its source turn in the metadata. The extractor
    itself needs a signed-in Claude Code, so this stands in for it."""
    turn = next(r for r in app.meko.records(datapack) if r.id == conversation)
    return app.meko.call(
        "memory_add", datapack_id=datapack, agent_id="research", conversation_id=conversation, text=text,
        metadata={"meko_source": "extract", "meko_message_id": json.loads(turn.text)["turns"][0]["id"]},
    )["results"][0]["id"]


# R2-3 -- what Meko derived by itself goes with the turn it came from
def test_extracted_memories_are_traced_to_their_turn(app, dp):
    sid, other = person(app, "Ulmar Fenwicke"), person(app, "Marisol Quennet")
    say = lambda s, t: app.gateway.converse(dp, "research", [{"input": t, "output": "Noted."}], (s,))  # noqa: E731
    mine, theirs = say(sid, "I have dialysis on Fridays."), say(other, "I like green tea.")
    plain = extracted(app, dp, mine, "Has a standing hospital visit.")
    promoted = extracted(app, dp, mine, "Unavailable at the end of the week.")
    app.meko.call("memory_promote", datapack_id=dp, agent_id="research", conversation_id=mine, memory_ids=[promoted])
    kept = extracted(app, dp, theirs, "Drinks tea.")
    report = app.eraser.erase(sid)
    found = {f["id"]: f["found_by"] for f in report["found"]}
    assert "source turn" in found[plain] and "source turn" in found[promoted]
    left = held(app, dp)
    assert not {plain, promoted} & set(left) and kept in left
    assert report["status"] == "complete", report["needs_review"]
    assert report["memory_extractor"] == app.meko.extractor()


def test_extractor_end_to_end(app, dp):
    """The real thing, where Meko's extractor has been turned on (`meko memory-extractor use claude`)."""
    if not app.meko.extractor()["enabled"]:
        pytest.skip("Meko's memory extractor is off: it needs a signed-in Claude Code")
    sid = person(app, "Ulmar Fenwicke")
    app.gateway.converse(dp, "research", [{"input": "Please remember I only take calls on Fridays.", "output": "Ok"}], (sid,))
    app.meko.rest("POST", "/settings/memory-extractor/run", timeout=300)
    learnt = [m["id"] for m in app.gateway.learnings(dp)]
    assert learnt
    app.eraser.erase(sid)
    assert not set(learnt) & set(held(app, dp))


# R2-3 -- learnings wait for a person, and only kept ones reach a draft
def test_learnings_are_kept_by_a_person(app, world):
    trace = world.team.segmentation("who wants calls, discounts, plans or email?")
    first = world.team.copy(trace)
    api = create_app(app)
    client = TestClient(api, headers={"Authorization": f"Bearer {api.state.token}"})
    note = world.notes[world.sid]["memory"]
    waiting = {m["id"] for m in client.get("/learnings").json()["learnings"]}
    assert note in waiting and first["lesson"] not in waiting  # promoted already
    assert client.post(f"/memories/{note}/keep").status_code == 200
    assert note not in {m["id"] for m in client.get("/learnings").json()["learnings"]}
    draft = world.team.copy(trace)["artifact"]
    assert app.db.one("SELECT approved FROM items WHERE meko_id = %s", (note,))["approved"]
    assert app.db.all("SELECT 1 FROM reads WHERE meko_id = %s AND agent_id = 'copy'", (note,))
    app.eraser.erase(world.sid)
    with pytest.raises(Shredded):
        app.gateway.read_artifact(world.customer, "copy", draft)


# R2-6 -- erasing one person does not rewrite everyone's text, and they can come back
def test_single_name_words_are_flagged_not_rewritten(app, dp):
    sid = person(app, "Priya Sharma", phone="9812300077")
    app.eraser.erase(sid)
    sweets = app.gateway.remember(dp, "copy", "Sharma Sweets sponsors the Diwali offer", about_no_one=True)
    agency = app.gateway.remember(dp, "copy", "Priya from the agency sends proofs", about_no_one=True)
    full = app.gateway.remember(dp, "copy", "Old row: Sharma, Priya", about_no_one=True)
    assert written(app, dp, sweets).count("Sharma Sweets") and "Priya from" in written(app, dp, agency)
    assert "Priya" not in written(app, dp, full) and "[erased]" in written(app, dp, full)
    queue = {r["id"]: r["why"] for r in app.gateway.review_queue(dp)}
    assert {sweets, agency} <= set(queue) and full not in queue


def test_fresh_consent_lifts_the_block(app, dp):
    who = [("name", "Priya Sharma"), ("phone", "9812300077")]
    app.eraser.erase(app.vault.register(who))
    api = create_app(app)
    client = TestClient(api, headers={"Authorization": f"Bearer {api.state.token}"})
    body = dict(who)
    assert client.post("/subjects", json=body).status_code == 409
    response = client.post("/subjects", json={**body, "fresh_consent": True})
    assert response.status_code == 201
    sid = response.json()["subject_id"]
    item = app.gateway.remember(dp, "research", "Priya Sharma on 9812300077 is back", (sid,))
    assert "[erased]" not in written(app, dp, item) and sid in written(app, dp, item)
    assert app.db.one("SELECT subject_id FROM consents")["subject_id"] == sid
    assert client.get("/review").json() == {"items": []}


# R2-8 -- other spellings of the same identifier are recognised
@pytest.mark.parametrize(
    ("identifier", "text"),
    [
        (("email", "qorvin.dast@example.com"), "qorvin.dast posted a review."),
        (("address", "14 Harbour Road"), "Deliver to 14 Harbour Rd."),
        (("name", "Zoé Quennet"), "Zoe Quennet rang."),
        (("name", "Ilsa Ombelu"), "1lsa 0mbelu rang."),
    ],
)
def test_other_spellings_do_not_survive(app, dp, identifier, text):
    sid = app.vault.register([identifier])
    item = app.meko.call(
        "memory_add", datapack_id=dp, agent_id="rogue", conversation_id=app.gateway.thread(dp, "research"), text=text
    )["results"][0]["id"]
    bare = identifier[0] == "email"  # a mailbox name alone may be plain words
    assert app.gateway.redact(text)[2 if bare else 1] == {sid}
    report = app.eraser.erase(sid)
    if bare or identifier[0] == "address":  # not proof on its own: it sends a record to a person
        assert item in {r["id"] for r in report["needs_review"]} and report["status"] == "needs_review"
    else:
        assert item not in held(app, dp)
    assert report["attack"]["recovered"] == []


def test_plural_and_misspelt_single_words_go_to_review_not_to_deletion(app, dp):
    sid = app.vault.register([("name", "Marek Aroste"), ("email", "info.desk@example.com")])
    items = [
        app.meko.call(
            "memory_add", datapack_id=dp, agent_id="rogue", conversation_id=app.gateway.thread(dp, "research"), text=t
        )["results"][0]["id"]
        for t in ("The Arostes household wants evenings.", "Ask ar0ste about it.")
    ]
    report = app.eraser.erase(sid)
    assert report["status"] == "needs_review" and set(items) <= set(held(app, dp))
    assert set(items) <= {r["id"] for r in report["needs_review"]}
    assert pii.handle("marketing@example.com") is None and pii.handle("ravikant@example.com") is None


# R2-9 -- what one datapack derives from another goes too
def test_lineage_crosses_datapacks(app, dp):
    sid, other = person(app, "Ulmar Fenwicke"), person(app, "Marisol Quennet")
    mine = app.gateway.remember(dp, "research", "Takes calls on Fridays.", (sid,))
    brand = app.datapack("brand")
    derived = app.gateway.remember(brand, "copy", "Friday is a good day to ring.", parents=(mine,))
    second = app.gateway.remember(brand, "copy", "Plan the Friday round.", parents=(derived,))
    theirs = app.gateway.remember(dp, "research", "Prefers tea.", (other,))
    kept = app.gateway.remember(brand, "copy", "Offer tea samples.", parents=(theirs,))
    with pytest.raises(ValueError):
        app.gateway.promote(dp, "copy", derived)  # reading and acting stay within the datapack named
    report = app.eraser.erase(sid)
    assert {derived, second} <= {f["id"] for f in report["found"]}
    assert not {derived, second} & set(held(app, brand)) and kept in held(app, brand)


def test_dropping_a_datapack_keeps_what_was_inherited_from_it(app, dp):
    sid = person(app, "Ulmar Fenwicke")
    mine = app.gateway.remember(dp, "research", "Takes calls on Fridays.", (sid,))
    brand = app.datapack("brand")
    derived = app.gateway.remember(brand, "copy", "Friday is a good day to ring.", parents=(mine,))
    app.gateway.delete_datapack(dp)
    report = app.eraser.erase(sid)
    assert derived in {f["id"] for f in report["found"]} and derived not in held(app, brand)
