"""What a public demo allows (CF_PUBLIC=1): rate limits, and no text of a visitor's own is ever stored.

Holding the token is still needed for everything. In addition, the only writes accepted are the ones the
web app's own story makes about its invented customers, word for word, so nobody can put real personal
data into the demo. Searches ("Try to get them back") store nothing.
"""

import hmac
import json
import re
import time

from fastapi.responses import JSONResponse
from fastapi.security.utils import get_authorization_scheme_param
from starlette.concurrency import run_in_threadpool

# The story's words: web/src/story.js says the same (tests/test_public.py holds them to it).
WISHES = ("a morning call", "a WhatsApp discount", "the premium renewal", "a festival email")
QUESTION = "who prefers mornings, discounts or renewal?"
UNNAMED = "Follow-up: ring before ten and send the renewal reminder early."
JOTTING = "One customer on the third floor asked us not to ring after lunch."
FIXED = ("customer call", "Noted for the campaign.", "A stated preference shapes future outreach.",
         "Read the call note.", "Save the preference.")
_OPEN = re.compile(r"/demo/(pair|reset|probe|try)|/erasures(/[^/]+/review)?")
_COSTLY = re.compile(r"/demo/(reset|probe|try)|/erasures|/campaigns")
MAX_BODY = 32_000


class Limiter:
    """A sliding one-minute window per key, in memory: one process, one small machine."""

    def __init__(self, clock=time.monotonic):
        self.clock, self.hits = clock, {}

    def allow(self, key: str, per_minute: int) -> bool:
        now = self.clock()
        if len(self.hits) > 10_000:
            self.hits.clear()
        recent = self.hits.setdefault(key, [])
        recent[:] = [t for t in recent if now - t < 60]
        if len(recent) >= per_minute:
            return False
        recent.append(now)
        return True


def story_write(path: str, body: dict, people: list[dict]) -> bool:
    """Whether this is a write the story itself makes."""
    live = [p for p in people if p.get("name") and p.get("phone")]
    texts = {UNNAMED, JOTTING, *FIXED}
    texts |= {f"{p['name']} (phone {p['phone']}) asked for {w} in the mornings." for p in live for w in WISHES}
    texts |= {f"Field visit: {p['name']} shops on weekends." for p in live}
    if path == "/campaigns":
        return body.get("question") == QUESTION
    if path in ("/memories", "/knowledge"):
        return body.get("text") in texts
    if path == "/conversations":
        said = [body.get("title", "conversation")]
        for turn in body["turns"]:
            said += [turn["input"], turn["output"], turn.get("reasoning") or "customer call", *turn.get("plan", [])]
        return all(s in texts for s in said)
    return False


def protect(api, people, token: str) -> None:
    """Add the limits to the app. people() gives the room's invented customers."""
    limiter = Limiter()

    def refuse(status, why):
        return JSONResponse({"detail": why}, status)

    @api.middleware("http")
    async def public_demo(request, call_next):
        # The path the router matches: request.url is rebuilt with the Host header, which the caller chooses.
        path, method = request.scope["path"], request.method
        if path.startswith("/assets/") or path == "/":
            return await call_next(request)
        who = request.client.host if request.client else "?"
        # Only the token holder's requests use up the shared budget: a stranger must not be able to spend it.
        scheme, given = get_authorization_scheme_param(request.headers.get("authorization"))
        holder = scheme.lower() == "bearer" and hmac.compare_digest(given.encode(), token.encode())
        costly = holder and method == "POST" and _COSTLY.fullmatch(path)
        if not limiter.allow(who, 240) or (
            costly and not (limiter.allow("costly " + who, 20) and limiter.allow("costly, everyone", 60))
        ):
            return refuse(429, "too many requests for this demo: wait a minute")
        if method not in ("GET", "HEAD"):
            if method != "POST":
                return refuse(403, "switched off in the public demo")
            length = request.headers.get("content-length", "")
            if not length.isdigit() or int(length) > MAX_BODY:
                return refuse(413, "request too large for this demo")
            if not _OPEN.fullmatch(path):
                try:
                    allowed = story_write(path, json.loads(await request.body()), await run_in_threadpool(people))
                except (ValueError, KeyError, TypeError, AttributeError):
                    allowed = False
                if not allowed:
                    return refuse(403, "the public demo stores only the story's own made-up notes")
        return await call_next(request)
