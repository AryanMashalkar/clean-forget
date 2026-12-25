"""The web app: the built frontend served beside the API, plus what a browser needs to show it.

`python -m cleanforget.web` (or `make web`) runs it on its own empty database schema with synthetic
customers. Everything under /demo except /demo/pair needs the same bearer token as the API.

The token is never in the bundle, a URL query or a log. The printed address carries a one-time pairing
code in its fragment (which a browser never sends to a server); the page trades it for the token once.
"""

import hmac
import json
import os
import random
import re
import secrets
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import pii
from .api import create_app
from .app import App
from .config import ROOT, Config
from .db import fresh_url
from .demo import BRAND, fake_customer, identifiers
from .eraser import NotActive
from .meko import MekoError
from .public import protect

DIST = ROOT / "web" / "dist"
NOISE = re.compile(r"(Document: note-[a-z]+|ref note-[a-z]+)\s*")
CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    "font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


class PairIn(BaseModel):
    code: str = Field(max_length=200)


class ProbeIn(BaseModel):
    subject_id: str = Field(max_length=100)
    terms: list[str] = Field(min_length=1, max_length=6)


def _turns(record) -> list[dict]:
    return json.loads(record.text).get("turns") or []


class TryIn(BaseModel):
    text: str = Field(min_length=2, max_length=200)


def _holds(typed: str, text: str) -> bool:
    """Whether text holds what was typed, ignoring case, accents and (from four characters) punctuation."""
    needle, hay = pii.normalize(typed).casefold().strip(), pii.normalize(text).casefold()
    squeezed = pii.compact(needle)
    return needle in hay or (len(squeezed) >= 4 and squeezed in pii.compact(hay))


def _answers(reply: dict) -> list[str]:
    found = reply.get("results") or []
    if isinstance(found, dict):  # context_search groups its answers by store
        conv = found.get("conversation") or {}
        found = [*(found.get("memory") or []), *(found.get("knowledge_base") or []), *(conv.get("hits") or [])]
    return [hit.get("memory") or hit.get("chunk_text") or hit.get("content") or "" for hit in found]


class World:
    """One room of synthetic customers: two datapacks and four registered people."""

    def __init__(self, svc: App):
        self.svc = svc
        self.subjects: list[str] = []
        self.lock = threading.Lock()

    def reset(self) -> None:
        svc = self.svc
        with self.lock:
            # Only ever this schema's own datapacks: the web app never shares a database with real data.
            for datapack in svc.db.datapacks():
                svc.gateway.delete_datapack(datapack)
            # Their data is gone with the datapacks, so earlier rooms' people go too: nothing would
            # ever erase them, and every write would go on being checked against all of them.
            svc.db.run("DELETE FROM identifiers")
            svc.db.run("UPDATE subjects SET wrapped_key = NULL, status = 'erased', erased_at = now() WHERE wrapped_key IS NOT NULL")
            self.subjects = []
            svc.datapack("customer")
            svc.gateway.add_knowledge(svc.datapack("brand"), "research", BRAND, about_no_one=True)
            rng = random.Random(secrets.randbits(64))
            self.subjects = [svc.vault.register(identifiers(fake_customer(rng))) for _ in range(4)]

    def people(self) -> list[dict]:
        live: dict[str, dict] = {}
        for subject, kind, value in self.svc.vault.live():
            live.setdefault(subject, {})[kind] = value
        status = {r["id"]: r["status"] for r in self.svc.db.all("SELECT id, status FROM subjects")}
        return [{"subject_id": s, "status": status[s], **live.get(s, {})} for s in self.subjects]

    def items(self) -> list[dict]:
        """What Meko holds right now, from a datapack export, with what a reader can make of it."""
        svc, gw = self.svc, self.svc.gateway
        out = []
        for role in ("brand", "customer"):
            for datapack in svc.db.datapacks(role):
                opened = {(r.store, r.id): r for r in gw.records(datapack)}
                rows = {r["meko_id"]: r for r in svc.db.all("SELECT * FROM items WHERE datapack_id = %s", (datapack,))}
                parents: dict[str, list[str]] = {}
                for r in svc.db.all("SELECT meko_id, parent_id FROM item_parents WHERE datapack_id = %s", (datapack,)):
                    parents.setdefault(r["meko_id"], []).append(r["parent_id"])
                for record in svc.meko.records(datapack):
                    item = self._item(record, opened.get((record.store, record.id), record), datapack)
                    if not item:
                        continue
                    row = rows.get(record.id) or {}
                    item.update(
                        id=record.id, datapack=datapack, role=role, store=record.store,
                        agent=record.agent_id or row.get("agent_id", ""),
                        parents=sorted(parents.get(record.id, [])), lesson=bool(row.get("is_lesson")),
                        about=sorted(svc.db.inherited([record.id])),
                        shown=gw.reveal(item["stored"]) if not item["encrypted"] else gw.reveal(item.pop("plain", "")),
                        created=json.loads(record.text.partition("\n")[0]).get("created_at", ""),
                    )
                    item.pop("plain", None)
                    # A draft quotes knowledge notes with the file name and ref the gateway wrapped them in.
                    item["shown"] = NOISE.sub("", item["shown"]).strip()
                    out.append(item)
        return out

    def _item(self, record, opened, datapack) -> dict | None:
        head, _, body = record.text.partition("\n")
        row = json.loads(head)
        if record.store in ("memory", "promoted"):
            return {"stored": row.get("text") or row.get("memory") or row.get("data") or "", "encrypted": False}
        if record.store == "conversation":
            turns = _turns(record)
            if not turns:  # an agent's empty working thread: nothing to read
                return None
            first = turns[0]
            return {"stored": first.get("input", ""), "encrypted": False, "reasoning": first.get("reasoning", ""),
                    "plan": len(first.get("plan") or []), "title": row.get("title", "")}
        if record.store == "knowledge":
            # Drop the file name and the de-duplication ref the gateway adds around the note.
            lines = [x for x in body.splitlines() if x.strip() and not re.match(r"(Document:|ref )", x)]
            return {"stored": "\n".join(lines), "encrypted": False}
        if record.agent_id == "eraser":  # the erasure report itself: shown as the report, not as a print
            return None
        plain = opened.text.partition("\n")[2]
        return {
            "stored": body, "encrypted": True, "plain": "" if plain == body else plain,
            "shredded": self.svc.vault.artifact_shredded(datapack, record.id),
        }

    def reports(self) -> dict:
        out = {}
        for subject in self.subjects:
            try:
                out[subject] = self.svc.eraser.report(subject)
            except NotActive:
                pass
        return out

    def hall(self) -> dict:
        with self.lock, self.svc.db.lock():
            return {"ready": bool(self.subjects), "people": self.people(), "items": self.items() if self.subjects else [],
                    "reports": self.reports(), "llm": self.svc.llm.name}

    def try_back(self, typed: str) -> dict:
        """Run the viewer's own words as searches and against every stored record. What they typed is
        sent to Meko only in unrecorded searches, and is neither stored nor logged nor echoed."""
        svc, gw = self.svc, self.svc.gateway
        if not svc.meko.local:  # what a Meko elsewhere records of a search cannot be checked from here
            raise HTTPException(409, "Meko is not on this computer, so nothing typed here is sent to it.")
        try:  # Meko's owner can have it keep every call's arguments: then the words would be stored
            kept = svc.meko.rest("GET", "/settings/call-contents", missing_ok=True)
            if kept.status_code != 404 and kept.json()["data"].get("keep"):
                raise HTTPException(409, "Meko is set to keep call contents, so nothing typed here is sent to it.")
        except (KeyError, ValueError):
            raise HTTPException(502, "could not check what Meko keeps of a call") from None
        answers, records = {}, []
        with svc.db.lock():
            for datapack in svc.db.datapacks():
                conversation = secrets.token_hex(16)
                for tool in ("context_search", "memory_search", "knowledgebase_search"):
                    args = {"datapack_id": datapack, "conversation_id": conversation, "query": typed}
                    if tool != "knowledgebase_search":
                        args["agent_id"] = "attacker"
                    for text in _answers(svc.meko.call(tool, unrecorded=True, **args)):
                        answers.setdefault(NOISE.sub("", text).strip(), None)
                for record in gw.records(datapack):
                    if record.store == "artifact" and record.agent_id == "eraser":
                        continue
                    held = " ".join(record.human)
                    if _holds(typed, held) or _holds(typed, gw.reveal(held)):
                        records.append({"store": record.store, "id": record.id})
        shown = [{"stored": t[:240], "reader": gw.reveal(t)[:240]} for t in answers if t]
        for answer in shown:
            answer["matches"] = _holds(typed, answer["stored"]) or _holds(typed, answer["reader"])
        shown.sort(key=lambda a: not a["matches"])
        return {
            "answers": len(shown), "matching": sum(a["matches"] for a in shown), "records": records,
            "closest": shown[:4],
        }

    def probe(self, subject: str, terms: list[str]) -> dict:
        """Ask Meko for the person the way the attacker does, and count the answers that still lead to them."""
        svc, gw = self.svc, self.svc.gateway
        if subject not in self.subjects:
            raise HTTPException(404, "no such subject in this room")
        results = []
        datapack = svc.datapack("customer")  # takes the lock exclusively, so before holding it shared
        with svc.db.lock():
            conversation = secrets.token_hex(16)
            for term in terms:
                needle = term.casefold()
                for tool in ("context_search", "memory_search", "knowledgebase_search"):
                    args = {"datapack_id": datapack, "conversation_id": conversation, "query": term[:200]}
                    if tool != "knowledgebase_search":
                        args["agent_id"] = "attacker"
                    # unrecorded: the query holds the raw name and must not be logged by Meko.
                    found = svc.meko.call(tool, unrecorded=True, **args).get("results") or []
                    if isinstance(found, dict):  # context_search groups its answers by store
                        conv = found.get("conversation") or {}
                        found = [*(found.get("memory") or []), *(found.get("knowledge_base") or []), *(conv.get("hits") or [])]
                    texts = [
                        hit.get("memory") or hit.get("chunk_text") or hit.get("content") or "" for hit in found
                    ]
                    leading = [
                        t for t in texts
                        if subject in t or needle in t.casefold() or needle in gw.reveal(t).casefold()
                    ]
                    results.append({"term": term, "tool": tool, "answers": len(texts), "leading": len(leading)})
        return {"probes": results}


def create_web_app(
    services: App | None = None, dist: Path = DIST, code: str | None = None, public: bool = False
) -> FastAPI:
    api = create_app(services)
    svc, private = api.state.services, api.state.private
    world = World(svc)
    if public:
        def room():
            with svc.db.lock():
                return world.people()

        protect(api, room, api.state.token)  # first, so that the headers below go on its refusals too
    api.add_middleware(GZipMiddleware, minimum_size=2000)
    pairing = [code or secrets.token_urlsafe(16)]
    api.state.pairing_code = pairing[0]

    @api.post("/demo/pair")
    def pair(body: PairIn):
        with world.lock:
            if not pairing or not hmac.compare_digest(body.code.encode(), pairing[0].encode()):
                raise HTTPException(401, "this pairing link was already used or is wrong: paste the token instead")
            pairing.clear()
            return {"token": api.state.token}

    @api.post("/demo/reset", dependencies=private)
    def reset():
        world.reset()
        return world.hall()

    @api.get("/demo/hall", dependencies=private)
    def hall():
        return world.hall()

    @api.post("/demo/probe", dependencies=private)
    def probe(body: ProbeIn):
        return world.probe(body.subject_id, body.terms)

    @api.post("/demo/try", dependencies=private)
    def try_back(body: TryIn):
        return world.try_back(body.text)

    @api.middleware("http")
    async def headers(request, call_next):
        response = await call_next(request)
        if not request.url.path.startswith(("/docs", "/redoc")):
            response.headers["Content-Security-Policy"] = CSP
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    if dist.is_dir():  # last, so that it never shadows an API route
        api.mount("/", StaticFiles(directory=dist, html=True), name="web")
    return api


def main() -> None:
    import uvicorn

    if not (DIST / "index.html").is_file():
        raise SystemExit("web/dist is missing: run `make web`, which builds it first")
    services = App(Config(database_url=fresh_url(Config().database_url, "web")))
    public = os.environ.get("CF_PUBLIC") == "1"
    host = os.environ.get("CF_HOST") or "127.0.0.1"
    if host not in ("127.0.0.1", "localhost") and not public:
        raise SystemExit("CF_HOST opens the app to the network: set CF_PUBLIC=1 for its limits (see DEPLOY.md)")
    app = create_web_app(services, public=public)
    port = int(os.environ.get("CF_PORT") or 8099)
    base = os.environ.get("CF_PUBLIC_URL") or f"http://127.0.0.1:{port}"
    print(f"\nClean Forget: open this once  ->  {base.rstrip('/')}/#pair={app.state.pairing_code}", flush=True)
    print(f"Another browser or a second visit asks for the API token: "
          f"od -An -tx1 {services.config.secrets_dir / 'api.token'} | tr -d ' \\n'\n", flush=True)
    uvicorn.run(app, host=host, port=port, log_level="warning")


if __name__ == "__main__":
    main()
