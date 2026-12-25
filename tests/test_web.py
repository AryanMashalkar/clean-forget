"""The browser-facing routes: pairing, the room, the probes and static files."""

from fastapi.testclient import TestClient

from cleanforget.web import create_web_app


def test_web_room_pair_read_probe_and_serve(app, tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<!doctype html><title>room</title>")
    api = create_web_app(app, dist, code="pair-me")
    client = TestClient(api)

    page = client.get("/")
    assert page.status_code == 200 and "script-src 'self'" in page.headers["content-security-policy"]
    assert api.state.token not in page.text
    for method, path in (("get", "/demo/hall"), ("post", "/demo/reset"), ("post", "/demo/probe")):
        assert getattr(client, method)(path).status_code == 401
    assert client.post("/demo/pair", json={"code": "wrong"}).status_code == 401
    token = client.post("/demo/pair", json={"code": "pair-me"}).json()["token"]
    assert token == api.state.token
    assert client.post("/demo/pair", json={"code": "pair-me"}).status_code == 401  # once only
    client.headers["Authorization"] = f"Bearer {token}"

    room = client.post("/demo/reset").json()
    assert room["ready"] and len(room["people"]) == 4 and [i["store"] for i in room["items"]] == ["knowledge"]
    person = room["people"][0]
    sid = person["subject_id"]
    turn = {"input": f"{person['name']} wants mornings", "output": "Noted", "reasoning": "preference"}
    talk = client.post("/conversations", json={"turns": [turn], "subjects": [sid]}).json()["id"]
    note = client.post("/memories", json={"text": turn["input"], "subjects": [sid], "parents": [talk]}).json()["id"]
    draft = client.post("/artifacts", json={"text": f"Dear {person['name']}", "parents": [note], "agent": "copy"}).json()["id"]

    items = {i["id"]: i for i in client.get("/demo/hall").json()["items"]}
    assert person["name"] not in items[note]["stored"] and person["name"] in items[note]["shown"]
    assert items[note]["parents"] == [talk] and items[draft]["about"] == [sid]
    assert items[draft]["stored"].startswith("CFENC1:") and person["name"] in items[draft]["shown"]

    terms = [person["name"], person["phone"]]
    probe = lambda: client.post("/demo/probe", json={"subject_id": sid, "terms": terms}).json()["probes"]  # noqa: E731
    assert sum(p["leading"] for p in probe()) > 0
    assert client.post("/demo/probe", json={"subject_id": "s_nobody", "terms": ["x"]}).status_code == 404

    before = client.get(f"/items/{note}/why").json()
    assert before["made_from"][0]["id"] == talk and before["trace"][0]["reasoning"] == "preference"
    assert person["name"] not in str(before) and before["erasure"] == []
    assert TestClient(api).get(f"/items/{note}/why").status_code == 401
    assert client.get("/items/nothing/why").status_code == 404
    reads = app.db.one("SELECT count(*) AS n FROM reads")["n"]

    report = client.post("/erasures", json={"subject_id": sid}).json()
    assert report["status"] == "complete", report
    after_why = client.get(f"/items/{note}/why").json()
    assert after_why["deleted"] and after_why["erasure"][0]["because"][0].startswith("deleted: found by")
    assert "trace with it" in after_why["unavailable"][0] and app.db.one("SELECT count(*) AS n FROM reads")["n"] == reads
    assert sum(p["leading"] for p in probe()) == 0
    after = client.get("/demo/hall").json()
    assert after["people"][0] == {"subject_id": sid, "status": "erased"}
    left = {i["id"]: i for i in after["items"]}
    assert note not in left and talk not in left and left[draft]["shredded"] and left[draft]["shown"] == ""
    assert after["reports"][sid]["hash"] == report["hash"]

    # The viewer's own words: found while a person is there, not after, and never stored anywhere.
    assert TestClient(api).post("/demo/try", json={"text": "anything"}).status_code == 401
    other = room["people"][1]
    client.post("/memories", json={"text": f"{other['name']} likes evenings", "subjects": [other["subject_id"]]})
    typed = "Zyqqorvan Blint"
    for text in (person["name"], person["phone"], typed):
        tried = client.post("/demo/try", json={"text": text}).json()
        assert tried["matching"] == 0 and tried["records"] == [] and tried["answers"] > 0, (text, tried)
        assert text != typed or typed not in str(tried)
    assert client.post("/demo/try", json={"text": other["name"]}).json()["records"]
    for datapack in app.db.datapacks():
        assert typed.encode() not in b"".join(app.meko.export(datapack).values())
        assert typed not in str(app.meko.questions(datapack))

    # A new room replaces the old one.
    assert draft not in {i["id"] for i in client.post("/demo/reset").json()["items"]}
    # Nothing of an earlier room's people is left to redact against; only the new four are live.
    assert {s for s, _, _ in app.vault.live()} == {p["subject_id"] for p in client.get("/demo/hall").json()["people"]}
    assert client.get("/reports/verify").json()["valid"]
