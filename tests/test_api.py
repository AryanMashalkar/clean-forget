"""The HTTP API, end to end."""

from fastapi.testclient import TestClient

from cleanforget.api import create_app


def test_api_flow_and_auth(app, people):
    api = create_app(app)
    client = TestClient(api)
    person = people[0]
    assert client.get("/health").json()["ok"]
    assert client.post("/subjects", json=person).status_code == 401
    assert client.post("/subjects", json=person, headers={"Authorization": "Bearer nope"}).status_code == 401
    client.headers["Authorization"] = f"Bearer {api.state.token}"

    sid = client.post("/subjects", json=person).json()["subject_id"]
    draft = client.post("/artifacts", json={"text": "offer", "subjects": [sid]}).json()["id"]
    assert client.get(f"/artifacts/{draft}").json()["text"] == "offer"
    note = client.post("/memories", json={"text": f"{person['name']} likes evenings", "subjects": [sid]}).json()["id"]
    turn = {"input": f"I am {person['name']}", "output": "Noted", "reasoning": "preference", "plan": ["save it"]}
    assert client.post("/conversations", json={"turns": [turn], "subjects": [sid]}).status_code == 201
    assert client.post("/knowledge", json={"text": "Evening visits work.", "parents": [note]}).status_code == 201
    hits = client.post("/search", json={"query": f"when to call {person['name']}"}).json()["hits"]
    assert note in {h["id"] for h in hits} and person["name"] not in str(hits)

    refused = client.post("/memories", json={"text": "new number 9988776655"})
    assert refused.status_code == 422 and "9988776655" not in refused.text
    echo = client.post("/memories", json={"text": person["name"], "lesson": "not-a-bool-" + person["phone"]})
    assert echo.status_code == 422 and person["name"] not in echo.text and person["phone"] not in echo.text
    assert client.post("/memories", json={"text": "x", "parents": ["missing"]}).status_code == 400

    assert len(client.get(f"/subjects/{sid}/items").json()) >= 3
    report = client.post("/erasures", json={"identifier": person["phone"]}).json()
    assert report["status"] == "complete", report
    assert client.get(f"/artifacts/{draft}").status_code == 410
    assert client.get(f"/erasures/{sid}").json()["hash"] == report["hash"]
    assert client.get("/reports/verify").json()["valid"]
    assert client.post("/erasures", json={"identifier": person["phone"]}).status_code == 404
    assert client.post("/subjects", json=person).status_code == 409
    assert client.get("/metrics").status_code == 200
