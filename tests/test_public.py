"""The public demo's limits."""

from pathlib import Path

from fastapi.testclient import TestClient

from cleanforget import public
from cleanforget.web import create_web_app


def test_the_allowed_words_are_the_story_s():
    story = (Path(__file__).parent.parent / "web" / "src" / "story.js").read_text()
    for words in (*public.WISHES, public.QUESTION, public.UNNAMED, public.JOTTING, *public.FIXED):
        assert words in story, words


def test_limiter():
    now = [0.0]
    limiter = public.Limiter(lambda: now[0])
    assert [limiter.allow("a", 2) for _ in range(3)] == [True, True, False] and limiter.allow("b", 2)
    now[0] = 61
    assert limiter.allow("a", 2)


def test_public_demo_stores_only_the_story(app, tmp_path):
    api = create_web_app(app, tmp_path / "none", code="c", public=True)
    client = TestClient(api, headers={"Authorization": f"Bearer {api.state.token}"})
    assert TestClient(api).post("/demo/reset", json={}).status_code == 401
    person = client.post("/demo/reset", json={}).json()["people"][0]
    note = f"{person['name']} (phone {person['phone']}) asked for a morning call in the mornings."
    about = {"subjects": [person["subject_id"]]}
    assert client.post("/memories", json={"text": note, **about}).status_code == 201
    turn = {"input": note, "output": "Noted for the campaign.", "plan": ["Save the preference."]}
    assert client.post("/conversations", json={"turns": [turn], "title": "customer call", **about}).status_code == 201
    mine = "Ravi Kumar lives at 4 Lake Road"
    for path, body in (
        ("/memories", {"text": mine, "about_no_one": True}),
        ("/conversations", {"turns": [{**turn, "reasoning": mine}]}),
        ("/conversations", {"turns": "nonsense"}),
        ("/subjects", {"name": "Ravi Kumar"}),
        ("/search", {"query": mine}),
        ("/artifacts", {"text": note}),
    ):
        assert client.post(path, json=body).status_code == 403, (path, body)
    assert client.delete(f"/datapacks/{app.db.datapacks('brand')[0]}").status_code == 403
    assert client.post("/demo/try", json={"text": mine}).status_code == 200
    assert client.post("/memories", content=b"x" * 40_000).status_code == 413
    assert 429 in [client.post("/demo/try", json={"text": "ab"}).status_code for _ in range(25)]


def test_a_stranger_cannot_spend_the_shared_budget_or_dodge_the_limits(app, tmp_path):
    api = create_web_app(app, tmp_path / "none", code="c", public=True)
    stranger = TestClient(api)
    assert {stranger.post("/demo/try", json={"text": "ab"}).status_code for _ in range(70)} == {401}
    holder = TestClient(api, headers={"Authorization": f"bearer {api.state.token}"})  # the scheme's case is free
    assert holder.post("/demo/try", json={"text": "ab"}).status_code == 200
    assert 429 in [holder.post("/demo/try", json={"text": "ab"}).status_code for _ in range(25)]
    # A Host header that rewrites request.url does not move a write past the story-only rule.
    note = {"text": "Ravi Kumar lives at 4 Lake Road", "about_no_one": True}
    assert holder.post("/memories", json=note, headers={"Host": "x/assets/?"}).status_code == 403


def test_nothing_typed_goes_to_a_meko_elsewhere(app, tmp_path, monkeypatch):
    api = create_web_app(app, tmp_path / "none", code="c")
    holder = TestClient(api, headers={"Authorization": f"Bearer {api.state.token}"})
    monkeypatch.setattr(app.meko, "local", False)
    monkeypatch.setattr(app.meko, "call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("sent")))
    assert holder.post("/demo/try", json={"text": "anything"}).status_code == 409
