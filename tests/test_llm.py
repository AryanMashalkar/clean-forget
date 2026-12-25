"""The HTTP model adapter, against a local stand-in for an OpenAI-compatible server (no real model)."""

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from cleanforget.llm import HttpLLM, from_env


@pytest.fixture
def stub():
    seen, replies = [], {}

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            prompt = body["messages"][0]["content"]
            seen.append((self.headers["Authorization"], prompt))
            kind = "select" if prompt.startswith("Which") else "draft" if "campaign message" in prompt else "lesson"
            data = json.dumps({"choices": [{"message": {"content": replies[kind]}}]}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/v1/chat/completions", seen, replies
    server.shutdown()


def test_agents_reason_through_the_adapter(app, world, people, stub, monkeypatch):
    url, seen, replies = stub
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("CF_LLM_URL", url)
    monkeypatch.setenv("CF_LLM_API_KEY", "test-key")
    llm = from_env()
    assert isinstance(llm, HttpLLM)
    world.team.llm = llm
    replies.update(select="0, 1", draft="Good morning! A renewal offer for you.", lesson="Mornings work.")
    trace = world.team.segmentation(f"does {people[0]['name']} want a morning call?")
    (turn,) = app.gateway.trace(world.customer, "research", trace)
    assert turn["reasoning"] == "Chosen by http." and len(turn["plan"]) == 2  # the model's choice
    campaign = world.team.copy(trace)
    assert campaign["sources"] == 2
    assert app.gateway.read_artifact(world.customer, "copy", campaign["artifact"]) == replies["draft"]
    assert len(seen) == 3 and all(key == "Bearer test-key" for key, _ in seen)
    # Only tokens ever left for the model.
    sent = " ".join(prompt for _, prompt in seen)
    for person in people[:4]:
        assert not any(v in sent for v in (*person["name"].split(), person["phone"], person["email"]))
    assert re.search(r"\[s_[0-9a-f]{12}:name\]", sent)
    # A model that leaks is not believed.
    replies["draft"] = "Ring 9988776655 today."
    leaked = world.team.copy(trace)["artifact"]
    assert "9988776655" not in app.gateway.read_artifact(world.customer, "copy", leaked)
