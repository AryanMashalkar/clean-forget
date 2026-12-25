"""HTTP API. Every route but /health needs the bearer token in <secrets dir>/api.token."""

import hmac

import psycopg
from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from .app import App
from .gateway import LeakError, NotActive
from .meko import MekoError
from .vault import Shredded, Suppressed, _key_file
from .why import why

Text = Field(min_length=1, max_length=20_000)


class SubjectIn(BaseModel):
    name: str | None = None
    phone: str | None = None
    email: str | None = None
    address: str | None = None
    id: str | None = None
    fresh_consent: bool = False


class About(BaseModel):
    subjects: list[str] = []
    parents: list[str] = []
    about_no_one: bool = False


class MemoryIn(About):
    text: str = Text
    agent: str = "research"
    lesson: bool = False


class Turn(BaseModel):
    input: str = Text
    output: str = Text
    reasoning: str = ""
    plan: list[str] = []


class ConversationIn(About):
    turns: list[Turn] = Field(min_length=1)
    agent: str = "research"
    title: str = "conversation"


class DocumentIn(About):
    text: str = Text
    agent: str = "research"


class AttributionIn(BaseModel):
    subjects: list[str] = []
    about_no_one: bool = False


class ReviewIn(BaseModel):
    item_id: str
    decision: str


class SearchIn(BaseModel):
    query: str = Text
    agent: str = "segmentation"
    subjects: list[str] = []


class CampaignIn(BaseModel):
    question: str = Text


class ErasureIn(BaseModel):
    subject_id: str | None = None
    identifier: str | None = None


def create_app(services: App | None = None) -> FastAPI:
    svc = services or App()
    token = _key_file(svc.config.secrets_dir / "api.token").hex()
    bearer = HTTPBearer(auto_error=False)

    def authorised(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
        if not credentials or not hmac.compare_digest(credentials.credentials.encode(), token.encode()):
            raise HTTPException(401, "missing or wrong bearer token", headers={"WWW-Authenticate": "Bearer"})

    api = FastAPI(title="Clean Forget", version="1.0", description=__doc__)
    api.state.token = token
    for error, status in ((LeakError, 422), (NotActive, 409), (Suppressed, 409), (Shredded, 410), (ValueError, 400), (MekoError, 502), (psycopg.DataError, 400)):
        api.add_exception_handler(
            error, lambda request, exc, status=status: JSONResponse(
                {"detail": "invalid input" if isinstance(exc, psycopg.DataError) else str(exc)}, status
            )
        )

    # The default 422 body echoes the input, which may be personal data.
    from fastapi.exceptions import RequestValidationError

    def invalid(request: Request, exc: RequestValidationError):
        return JSONResponse({"detail": [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]}, 422)

    api.add_exception_handler(RequestValidationError, invalid)

    @api.get("/health")
    def health():
        return {"ok": True, "llm": svc.llm.name}

    private = [Depends(authorised)]
    api.state.private, api.state.services = private, svc  # for web.py, which adds routes
    customer = lambda: svc.datapack("customer")  # noqa: E731
    gw = svc.gateway

    @api.post("/subjects", status_code=201, dependencies=private)
    def register(body: SubjectIn):
        identifiers = [(k, v) for k, v in body.model_dump(exclude={"fresh_consent"}).items() if v]
        return {"subject_id": svc.vault.register(identifiers, body.fresh_consent)}

    @api.post("/memories", status_code=201, dependencies=private)
    def remember(body: MemoryIn):
        return {"id": gw.remember(customer(), body.agent, body.text, body.subjects, body.parents, body.lesson, body.about_no_one)}

    @api.post("/memories/{item_id}/promote", dependencies=private)
    def promote(item_id: str):
        return {"id": gw.promote(customer(), "copy", item_id)}

    @api.post("/items/{item_id}/attribute", dependencies=private)
    def attribute(item_id: str, body: AttributionIn):
        gw.attribute(customer(), "copy", item_id, body.subjects, body.about_no_one)
        return {"id": item_id}

    @api.get("/items/{item_id}/why", dependencies=private)
    def item_why(item_id: str):
        """Who wrote and read an item, its lineage and decision trace, and why it was deleted or kept."""
        found = why(svc, item_id)
        if not found:
            raise HTTPException(404, "no such item")
        return found

    @api.get("/review", dependencies=private)
    def review():
        return {"items": gw.review_queue(customer())}

    @api.get("/learnings", dependencies=private)
    def learnings():
        return {"learnings": gw.learnings(customer()), "extractor": svc.meko.extractor()}

    @api.post("/memories/{item_id}/keep", dependencies=private)
    def keep(item_id: str):
        return {"id": gw.keep(customer(), "copy", item_id)}

    @api.post("/conversations", status_code=201, dependencies=private)
    def converse(body: ConversationIn):
        turns = [t.model_dump() for t in body.turns]
        return {"id": gw.converse(customer(), body.agent, turns, body.subjects, body.parents, body.title, body.about_no_one)}

    @api.post("/knowledge", status_code=201, dependencies=private)
    def knowledge(body: DocumentIn):
        return {"id": gw.add_knowledge(customer(), body.agent, body.text, body.subjects, body.parents, body.about_no_one)}

    @api.post("/artifacts", status_code=201, dependencies=private)
    def artifact(body: DocumentIn):
        return {"id": gw.add_artifact(customer(), body.agent, body.text, body.subjects, body.parents, body.about_no_one)}

    @api.get("/artifacts/{item_id}", dependencies=private)
    def read_artifact(item_id: str):
        return {"text": gw.read_artifact(customer(), "copy", item_id)}

    @api.post("/search", dependencies=private)
    def search(body: SearchIn):
        hits = gw.search(customer(), body.agent, body.query, body.subjects)
        return {"hits": hits, "token_savings": gw.token_savings}

    @api.post("/campaigns", status_code=201, dependencies=private)
    def campaign(body: CampaignIn):
        team = svc.team()
        return team.copy(team.segmentation(body.question))

    @api.post("/erasures", dependencies=private)
    def erase(body: ErasureIn):
        subjects = [body.subject_id] if body.subject_id else svc.vault.find(body.identifier or "")
        if not subjects:
            raise HTTPException(404, "no such subject")
        if len(subjects) > 1:
            raise HTTPException(409, {"detail": "several subjects match: erase by subject_id", "subjects": subjects})
        return svc.eraser.erase(subjects[0])

    @api.get("/erasures/{subject_id}", dependencies=private)
    def report(subject_id: str):
        return svc.eraser.report(subject_id)

    @api.post("/erasures/{subject_id}/review", dependencies=private)
    def resolve(subject_id: str, body: ReviewIn):
        """A person keeps or deletes an item the report sent to review; a new report is chained."""
        return svc.eraser.resolve(subject_id, body.item_id, body.decision)

    @api.get("/reports/verify", dependencies=private)
    def verify():
        return svc.eraser.verify_chain()

    @api.get("/subjects/{subject_id}/items", dependencies=private)
    def items(subject_id: str):
        return [
            row
            for datapack in svc.db.datapacks()
            for row in svc.db.all(
                "SELECT datapack_id, meko_id, kind, agent_id, deleted_at FROM items "
                "WHERE datapack_id = %s AND meko_id = ANY(%s)",
                (datapack, list(svc.db.descendants_of(datapack, subject_id))),
            )
        ]

    @api.delete("/datapacks/{datapack}", dependencies=private)
    def delete_datapack(datapack: str):
        """Drop a whole datapack: the remedy when a report lists something that cannot be deleted."""
        gw.delete_datapack(datapack)
        return {"deleted": datapack}

    @api.get("/metrics", dependencies=private)
    def metrics():
        """Meko's own context-size and token-savings estimates for the customer datapack."""
        return svc.meko.call("datapack_metrics", datapack_id=customer(), conversation_id=gw.thread(customer(), "research"))

    return api
