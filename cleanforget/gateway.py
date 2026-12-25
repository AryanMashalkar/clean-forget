"""The only door to Meko: redacts every text on the way in and records lineage.

No raw identifier is ever sent to Meko; what cannot be redacted is refused.
"""

import base64
import functools
import tempfile
import uuid
from pathlib import Path

from . import pii
from .db import DB
from .meko import Meko
from .vault import Vault

ARTIFACT_MAGIC = "CFENC1:"
_LETTERS = str.maketrans("0123456789", "ghijklmnop")


class LeakError(ValueError):
    """Refused: the text still looks personal. The message never quotes it."""


class NotActive(ValueError):
    """The subject is unknown, being erased or erased."""


def _locked(method):
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self.db.lock():
            return method(self, *args, **kwargs)

    return wrapper


class Gateway:
    def __init__(self, db: DB, vault: Vault, meko: Meko):
        self.db, self.vault, self.meko = db, vault, meko
        self._threads: dict[tuple[str, str], str] = {}

    def create_datapack(self, role: str) -> str:
        datapack = self.meko.create_datapack(f"cf-{role}-{uuid.uuid4().hex[:8]}", uuid.uuid4().hex)
        self.db.run("INSERT INTO datapacks VALUES (%s, %s)", (datapack, role))
        return datapack

    # -- redaction ------------------------------------------------------------------------------

    def redact(self, text: str, scope: tuple[str, ...] = (), live=None) -> tuple[str, set[str]]:
        """Return (safe text, subjects it is about). scope names the subjects being discussed."""
        live = self.vault.live() if live is None else live
        text = pii.normalize(text)
        order = {"email": 0, "phone": 1, "address": 2, "id": 3, "name": 4}
        # Subjects in scope win when two people share a value; longer values go first.
        for subject, kind, value in sorted(live, key=lambda r: (order[r[1]], -len(r[2]), r[0] not in scope)):
            owners = [s for s, k, v in live if k == kind and pii.compact(v) == pii.compact(value)]
            if subject not in scope and len(owners) > 1 and pii.matcher(kind, value).search(text):
                if not set(owners) & set(scope):
                    raise LeakError("ambiguous identifier: name the subject")
                continue
            text = pii.matcher(kind, value).sub(f"[{subject}:{kind}]", text)
        parts: dict[str, set[str]] = {}
        for subject, kind, value in live:
            if kind == "name":
                for part in pii.words(value):
                    if len(part) >= 3:
                        parts.setdefault(part.casefold(), set()).add(subject)
        for part, owners in parts.items():
            pattern = pii.matcher("part", part)
            outside = pii.TOKEN.split(text)  # tokens hold no names; only test the rest
            if not any(pattern.search(chunk) for chunk in outside[::2]):
                continue
            candidates = owners & set(scope) or owners
            if len(candidates) != 1:
                raise LeakError("ambiguous name: name the subject")
            text = pattern.sub(f"[{next(iter(candidates))}:name]", text)
        text = self.vault.suppress_text(text)
        reasons = pii.leak_reasons(text, [(k, v) for _, k, v in live])
        if reasons:
            raise LeakError("refused, still looks personal: " + ", ".join(reasons))
        return text, {m.group(1) for m in pii.TOKEN.finditer(text)}

    def reveal(self, text: str) -> str:
        """Put real values back for sending to the customer. Erased subjects stay erased."""
        values = {(s, k): v for s, k, v in self.vault.live()}
        return pii.TOKEN.sub(lambda m: values.get((m.group(1), m.group(0)[1:-1].split(":")[1]), "[erased]"), text)

    def _require_active(self, subjects) -> None:
        if not subjects:
            return
        rows = self.db.all("SELECT id FROM subjects WHERE id = ANY(%s) AND status = 'active'", (list(subjects),))
        if len(rows) != len(set(subjects)):
            raise NotActive("unknown or erased subject")

    def _require_parents(self, datapack, parents) -> None:
        rows = self.db.all(
            "SELECT meko_id FROM items WHERE datapack_id = %s AND meko_id = ANY(%s) AND deleted_at IS NULL",
            (datapack, list(parents)),
        )
        if len(rows) != len(set(parents)):
            raise ValueError("unknown or deleted parent item")

    def _prepare(self, datapack, texts, subjects, parents=()) -> tuple[list[str], set[str]]:
        self._require_parents(datapack, parents)
        live, found, safe = self.vault.live(), set(subjects), []
        for text in texts:
            clean, mentioned = self.redact(text, tuple(subjects), live)
            safe.append(clean)
            found |= mentioned
        self._require_active(found)
        return safe, found

    def thread(self, datapack: str, agent: str) -> str:
        """The agent's working conversation: Meko's tools all need a conversation id."""
        if (datapack, agent) not in self._threads:
            reply = self.meko.call(
                "conversation_create", datapack_id=datapack, agent_id=agent, title=f"{agent} working notes"
            )
            self._threads[datapack, agent] = reply["id"]
        return self._threads[datapack, agent]

    # -- writes ---------------------------------------------------------------------------------

    @_locked
    def remember(self, datapack, agent, text, subjects=(), parents=(), lesson=False) -> str:
        (safe,), found = self._prepare(datapack, [text], subjects, parents)
        reply = self.meko.call(
            "memory_add", datapack_id=datapack, agent_id=agent,
            conversation_id=self.thread(datapack, agent), text=safe,
        )
        meko_id = reply["results"][0]["id"]
        self.db.add_item(datapack, meko_id, "memory", agent, found, parents, lesson)
        return meko_id

    @_locked
    def promote(self, datapack, agent, meko_id) -> str:
        self._require_parents(datapack, [meko_id])
        reply = self.meko.call(
            "memory_promote", datapack_id=datapack, agent_id=agent,
            conversation_id=self.thread(datapack, agent), memory_ids=[meko_id],
        )
        if meko_id not in reply["inserted_ids"] + reply["updated_ids"]:
            raise ValueError("memory could not be promoted")
        self.db.run("UPDATE items SET kind = 'promoted' WHERE datapack_id = %s AND meko_id = %s", (datapack, meko_id))
        return meko_id

    @_locked
    def converse(self, datapack, agent, turns, subjects=(), parents=(), title="conversation") -> str:
        """Store a conversation. Each turn: {input, output, reasoning?, plan?} (the decision trace)."""
        texts = [title]
        for t in turns:
            texts += [t["input"], t["output"], t.get("reasoning", ""), *t.get("plan", [])]
        safe, found = self._prepare(datapack, texts, subjects, parents)
        it = iter(safe)
        conversation = self.meko.call("conversation_create", datapack_id=datapack, agent_id=agent, title=next(it))["id"]
        # Recorded first, so that a failure part-way still leaves it in the lineage.
        self.db.add_item(datapack, conversation, "conversation", agent, found, parents)
        for turn in turns:
            args = {"input": next(it), "output": next(it)}
            reasoning, plan = next(it), [next(it) for _ in turn.get("plan", [])]
            if reasoning:
                args["reasoning"] = reasoning
            if plan:
                args["plan"] = plan
            self.meko.call(
                "conversation_add_message", datapack_id=datapack, agent_id=agent,
                conversation_id=conversation, **args,
            )
        return conversation

    @_locked
    def add_knowledge(self, datapack, agent, text, subjects=(), parents=()) -> str:
        (safe,), found = self._prepare(datapack, [text], subjects, parents)
        with tempfile.TemporaryDirectory() as folder:
            # Letters only: Meko puts the file name in the text, and digits would look like a phone number.
            path = Path(folder) / f"note-{uuid.uuid4().hex.translate(_LETTERS)}.md"
            path.write_text(f"{safe}\n\nref {path.stem}\n")  # the ref stops Meko de-duplicating files
            document = self.meko.upload_document(datapack, self.thread(datapack, agent), path)
        self.db.add_item(datapack, document, "knowledge", agent, found, parents)
        return document

    @_locked
    def add_artifact(self, datapack, agent, text, subjects=(), parents=()) -> str:
        """Meko cannot delete artifacts, so one about people is stored encrypted under their keys."""
        (safe,), found = self._prepare(datapack, [text], subjects, parents)
        rows = self.db.all(
            "SELECT DISTINCT subject_id FROM item_subjects WHERE datapack_id = %s AND meko_id = ANY(%s)",
            (datapack, list(parents)),
        )
        found |= {r["subject_id"] for r in rows}
        self._require_active(found)
        data = safe.encode()
        if found:
            # Who it is about stays in Postgres, so Meko holds no pseudonym in the clear.
            data = ARTIFACT_MAGIC.encode() + base64.b64encode(self.vault.encrypt_for(list(found), data))
        reply = self.meko.call(
            "artifact_put", datapack_id=datapack, agent_id=agent, conversation_id=self.thread(datapack, agent),
            filename=f"artifact-{uuid.uuid4().hex}.txt", content_type="text/plain",
            content_base64=base64.b64encode(data).decode(),
        )
        self.db.add_item(
            datapack, reply["artifact_id"], "artifact", agent, found, parents, content_hash=reply["content_hash"]
        )
        return reply["artifact_id"]

    def read_artifact(self, datapack, agent, artifact_id) -> str:
        row = self.db.one("SELECT content_hash FROM items WHERE datapack_id = %s AND meko_id = %s", (datapack, artifact_id))
        if not row:
            raise ValueError("unknown artifact")
        data = self.meko.get_artifact(datapack, self.thread(datapack, agent), row["content_hash"])
        if not data.startswith(ARTIFACT_MAGIC.encode()):
            return data.decode()
        subjects = self.db.all(
            "SELECT subject_id FROM item_subjects WHERE datapack_id = %s AND meko_id = %s", (datapack, artifact_id)
        )
        body = base64.b64decode(data[len(ARTIFACT_MAGIC):])
        return self.vault.decrypt_for([r["subject_id"] for r in subjects], body).decode()

    # -- reads ----------------------------------------------------------------------------------

    @_locked
    def search(self, datapack, agent, query, subjects=()) -> list[dict]:
        """context_search with a redacted query. Each hit carries the lineage id it came from."""
        safe, _ = self.redact(query, tuple(subjects))
        reply = self.meko.call(
            "context_search", datapack_id=datapack, agent_id=agent,
            conversation_id=self.thread(datapack, agent), query=safe,
        )
        results = reply["results"]
        hits = [{"source": "memory", "id": r["id"], "text": r["memory"]} for r in results.get("memory") or []]
        for r in results.get("knowledge_base") or []:
            promoted = (r.get("metadata_filters") or {}).get("memory_id")
            hits.append({"source": "knowledge", "id": promoted or r["document_id"], "text": r["chunk_text"]})
        conversation = results.get("conversation") or {}
        for r in conversation.get("hits") or []:
            hits.append(
                {"source": "conversation", "id": r.get("conversation_id"), "text": r.get("chunk_text") or r.get("text", "")}
            )
        self.token_savings = reply.get("token_savings", {})
        return hits
