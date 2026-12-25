"""The only door to Meko: redacts every text on the way in and records lineage.

Identifiers it recognises never reach Meko raw; text that still looks personal is refused.
"""

import base64
import functools
import tempfile
import uuid
from dataclasses import replace
from pathlib import Path

from . import pii
from .db import DB
from .meko import Meko, MekoError, MekoGone
from .vault import Shredded, Vault

ARTIFACT_MAGIC = "CFENC1:"
AGENTS = ("research", "segmentation", "copy", "eraser", "attacker")
_LETTERS = str.maketrans("0123456789", "ghijklmnop")


class LeakError(ValueError):
    """Refused: the text still looks personal. The message never quotes it."""


class NotActive(ValueError):
    """The subject is unknown, being erased or erased."""


def _locked(method):
    @functools.wraps(method)
    def wrapper(self, datapack, agent, *args, **kwargs):
        # Meko stores the agent's name as it is given, so only known ones are let through.
        if agent not in AGENTS:
            raise ValueError("unknown agent: use one of " + ", ".join(AGENTS))
        with self.db.lock():
            return method(self, datapack, agent, *args, **kwargs)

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

    def delete_datapack(self, datapack: str) -> None:
        """Delete a whole datapack and its lineage: the remedy for what cannot be deleted one by one."""
        with self.db.lock(exclusive=True):
            if datapack not in self.db.datapacks():
                raise ValueError("unknown datapack")
            try:
                self.meko.call("datapack_delete", datapack_id=datapack, conversation_id=uuid.uuid4().hex)
            except MekoError:
                pass  # perhaps already gone: the export below decides
            try:
                self.meko.export(datapack)
            except MekoGone:
                pass
            else:
                raise MekoError("datapack_delete: the datapack is still there")
            # Items elsewhere that were derived from this datapack keep what they inherited from it.
            children = self.db.all(
                "SELECT DISTINCT p.datapack_id, p.meko_id, p.parent_id FROM item_parents p "
                "JOIN items i ON i.meko_id = p.parent_id WHERE i.datapack_id = %s AND p.datapack_id <> %s",
                (datapack, datapack),
            )
            for child in children:
                for subject in self.db.inherited([child["parent_id"]]):
                    self.db.run(
                        "INSERT INTO item_subjects VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                        (child["datapack_id"], child["meko_id"], subject),
                    )
            with self.db.connect() as conn:
                for table in ("artifact_keys", "flags", "unattributed", "reads", "weak_mentions", "item_parents", "item_subjects", "items"):
                    conn.execute(f"DELETE FROM {table} WHERE datapack_id = %s", (datapack,))
                conn.execute("DELETE FROM datapacks WHERE id = %s", (datapack,))
            self._threads = {k: v for k, v in self._threads.items() if k[0] != datapack}

    # -- redaction ------------------------------------------------------------------------------

    def redact(self, text: str, scope: tuple[str, ...] = (), live=None, claim=None) -> tuple[str, set[str], set[str]]:
        """Return (safe text, subjects it is about, subjects it only may be about).

        scope names the subjects being discussed. A single word of the name of someone outside it is
        hidden as "[name]" and only noted: it may be another person, or an ordinary word.
        claim names who an address or id in the text may be attributed to (by default: scope, else whoever
        is named by name, phone or email, else anyone). Anyone else's is hidden as "[address]" or "[id]"
        and only noted: addresses and short numbers are shared, so a match alone is no proof.
        """
        live = self.vault.live() if live is None else live
        text = pii.normalize(text)
        if "\x00" in text:
            raise ValueError("text holds a NUL character")
        issued = {(s, k) for s, k, _ in live}
        rest = pii.TOKEN.sub(lambda m: " " if (m[1], m[0][1:-1].split(":")[1]) in issued else m[0], text)
        if pii.TOKEN_LIKE.search(rest):
            raise LeakError("refused: holds something shaped like a token that was never issued")
        claim = claim if claim is not None else (set(scope) or pii.named(text, live) or None)
        weak: set[str] = set()
        preferred = set(scope) or claim or set()
        order = {"email": 0, "phone": 1, "address": 2, "id": 3, "name": 4}
        # Declared subjects win when two people share a value; longer values go first.
        for subject, kind, value in sorted(live, key=lambda r: (order[r[1]], -len(r[2]), r[0] not in preferred)):
            if kind == "name" and len(pii.words(value)) < 2:
                continue  # one word only: treated as a part below
            owners = {s for s, k, v in live if k == kind and pii.compact(v) == pii.compact(value)}
            if kind in pii.SOFT and claim is not None and subject not in claim:
                if not owners & claim:
                    text, count = pii.replace(pii.matcher(kind, value), f"[{kind}]", text)
                    weak |= owners if count else set()
                continue
            skip = None
            if kind == "name" and subject not in set(scope):
                # A name alone never files a record under someone when it was declared to be about another
                # customer, nor when it is part of a longer name. The words are hidden and reviewed below.
                sure = any(pii.matcher(k, v).search(text) for s, k, v in live if s == subject and k in ("email", "phone"))
                if claim and subject not in claim and not sure:
                    continue
                skip = pii.another_name
            replaced, count = pii.replace(pii.matcher(kind, value), f"[{subject}:{kind}]", text, skip)
            if count and len(owners) > 1 and subject not in preferred:
                if not owners & preferred:
                    raise LeakError("ambiguous identifier: name the subject")
                continue
            text = replaced
        # A mailbox name alone is a token only for a subject being discussed. Anywhere else it may be plain
        # words, so it is hidden and left for review.
        for subject, kind, value in live:
            alone = pii.handle_matcher(value) if kind == "email" else None
            if alone:
                ours = subject in set(scope)
                text, count = pii.replace(alone, f"[{subject}:email]" if ours else "[id]", text)
                weak |= {subject} if count and not ours else set()
        parts: dict[str, set[str]] = {}
        for subject, kind, value in live:
            if kind == "name":
                for part in pii.name_parts(value):
                    parts.setdefault(part.casefold(), set()).add(subject)
        for part, owners in sorted(parts.items(), key=lambda p: -len(p[0])):
            named = owners & set(scope)
            replaced, count = pii.replace(
                pii.matcher("part", part), f"[{min(named)}:name]" if named else "[name]", text
            )
            if count and len(named) > 1:
                raise LeakError("ambiguous name: name one subject")
            if count and not named:
                weak |= owners
            text = replaced
        text = self.vault.suppress_text(text)
        reasons = pii.leak_reasons(text, [(k, v) for _, k, v in live])
        if reasons:
            raise LeakError("refused, still looks personal: " + ", ".join(reasons))
        return text, {m.group(1) for m in pii.TOKEN.finditer(text)}, weak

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
        """Parents may live in another datapack (a brand item derived from a customer memory)."""
        rows = self.db.all(
            "SELECT DISTINCT meko_id FROM items WHERE meko_id = ANY(%s) AND deleted_at IS NULL", (list(parents),)
        )
        if len(rows) != len(set(parents)):
            raise ValueError("unknown or deleted parent item")

    def _require_item(self, datapack, meko_id) -> None:
        if not self.db.one(
            "SELECT 1 AS yes FROM items WHERE datapack_id = %s AND meko_id = %s AND deleted_at IS NULL",
            (datapack, meko_id),
        ):
            raise ValueError("unknown or deleted item")

    def _prepare(self, datapack, texts, subjects, parents=(), about_no_one=False) -> tuple[list[str], dict]:
        """Redact texts. Also returns what to record: direct subjects, parents, weak mentions, and whether
        nobody said whom it is about (no subject named or recognised, no parent, no "about no one")."""
        self._require_parents(datapack, parents)
        live, found, weak, safe = self.vault.live(), set(subjects), set(), []
        claim = set(subjects) | self._inherited(parents)
        if not claim and not about_no_one:  # nobody declared: whoever is named, else anyone
            claim = set().union(*(pii.named(pii.normalize(t), live) for t in texts)) or None
        for text in texts:
            clean, mentioned, maybe = self.redact(text, tuple(subjects), live, claim)
            safe.append(clean)
            found |= mentioned
            weak |= maybe
        self._require_active(found | self._inherited(parents))
        return safe, {
            "subjects": found, "parents": parents, "weak": weak - found,
            "unattributed": not (found or parents or about_no_one),
            "flagged": any(map(self.vault.holds_erased_word, safe)),
        }

    def _inherited(self, parents) -> set[str]:
        """Subjects a child of these parents would carry. Finished erasures no longer pass down."""
        rows = self.db.all(
            "SELECT id FROM subjects WHERE id = ANY(%s) AND status <> 'erased'",
            (list(self.db.inherited(parents)),),
        )
        return {r["id"] for r in rows}

    def thread(self, datapack: str, agent: str) -> str:
        """The agent's working conversation: Meko's tools all need a conversation id."""
        if (datapack, agent) not in self._threads:
            reply = self.meko.call(
                "conversation_create", datapack_id=datapack, agent_id=agent, title=f"{agent} working notes"
            )
            self.db.add_item(datapack, reply["id"], "conversation", agent)
            self._threads[datapack, agent] = reply["id"]
        return self._threads[datapack, agent]

    # -- writes ---------------------------------------------------------------------------------

    @_locked
    def remember(self, datapack, agent, text, subjects=(), parents=(), lesson=False, about_no_one=False) -> str:
        (safe,), about = self._prepare(datapack, [text], subjects, parents, about_no_one)
        reply = self.meko.call(
            "memory_add", datapack_id=datapack, agent_id=agent,
            conversation_id=self.thread(datapack, agent), text=safe,
        )
        for result in reply["results"]:
            self.db.add_item(datapack, result["id"], "memory", agent, lesson=lesson, **about)
        return reply["results"][0]["id"]

    @_locked
    def promote(self, datapack, agent, meko_id) -> str:
        self._require_item(datapack, meko_id)
        reply = self.meko.call(
            "memory_promote", datapack_id=datapack, agent_id=agent,
            conversation_id=self.thread(datapack, agent), memory_ids=[meko_id],
        )
        if meko_id not in reply["inserted_ids"] + reply["updated_ids"]:
            raise ValueError("memory could not be promoted")
        self.db.run("UPDATE items SET kind = 'promoted' WHERE datapack_id = %s AND meko_id = %s", (datapack, meko_id))
        return meko_id

    @_locked
    def converse(self, datapack, agent, turns, subjects=(), parents=(), title="conversation", about_no_one=False) -> str:
        """Store a conversation. Each turn: {input, output, reasoning?, plan?} (the decision trace)."""
        texts = [title]
        for t in turns:
            texts += [t["input"], t["output"], t.get("reasoning", ""), *t.get("plan", [])]
        safe, about = self._prepare(datapack, texts, subjects, parents, about_no_one)
        it = iter(safe)
        conversation = self.meko.call("conversation_create", datapack_id=datapack, agent_id=agent, title=next(it))["id"]
        # Recorded first, so that a failure part-way still leaves it in the lineage.
        self.db.add_item(datapack, conversation, "conversation", agent, **about)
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
    def add_knowledge(self, datapack, agent, text, subjects=(), parents=(), about_no_one=False) -> str:
        (safe,), about = self._prepare(datapack, [text], subjects, parents, about_no_one)
        with tempfile.TemporaryDirectory() as folder:
            # Letters only: Meko puts the file name in the text, and digits would look like a phone number.
            path = Path(folder) / f"note-{uuid.uuid4().hex.translate(_LETTERS)}.md"
            path.write_text(f"{safe}\n\nref {path.stem}\n")  # the ref stops Meko de-duplicating files
            document = self.meko.upload_document(datapack, self.thread(datapack, agent), path)
        self.db.add_item(datapack, document, "knowledge", agent, **about)
        return document

    @_locked
    def add_artifact(self, datapack, agent, text, subjects=(), parents=(), about_no_one=False) -> str:
        """Meko cannot delete artifacts, so each is stored encrypted under its own key, kept in Postgres.
        Whoever it turns out to be about, erasing them destroys that key."""
        (safe,), about = self._prepare(datapack, [text], subjects, parents, about_no_one)
        cipher, wrapped = self.vault.seal_artifact(datapack, safe.encode())
        reply = self.meko.call(
            "artifact_put", datapack_id=datapack, agent_id=agent, conversation_id=self.thread(datapack, agent),
            filename=f"artifact-{uuid.uuid4().hex}.txt", content_type="text/plain",
            content_base64=base64.b64encode(ARTIFACT_MAGIC.encode() + base64.b64encode(cipher)).decode(),
        )
        self.db.run(
            "INSERT INTO artifact_keys VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
            (datapack, reply["artifact_id"], wrapped),
        )
        self.db.add_item(
            datapack, reply["artifact_id"], "artifact", agent, content_hash=reply["content_hash"], **about
        )
        return reply["artifact_id"]

    def read_artifact(self, datapack, agent, artifact_id) -> str:
        row = self.db.one("SELECT content_hash FROM items WHERE datapack_id = %s AND meko_id = %s", (datapack, artifact_id))
        if not row:
            raise ValueError("unknown artifact")
        data = self.meko.get_artifact(datapack, self.thread(datapack, agent), row["content_hash"])
        self._seen(datapack, agent, artifact_id)
        if not data.startswith(ARTIFACT_MAGIC.encode()):
            return data.decode()
        body = base64.b64decode(data[len(ARTIFACT_MAGIC):])
        return self.vault.open_artifact(datapack, artifact_id, body).decode()

    def records(self, datapack: str) -> list:
        """Meko's records, with every artifact whose key still exists opened: what a reader can get."""
        out = []
        for record in self.meko.records(datapack):
            head, _, body = record.text.partition("\n")
            if record.store == "artifact" and body.startswith(ARTIFACT_MAGIC):
                try:
                    cipher = base64.b64decode(body[len(ARTIFACT_MAGIC):])
                    plain = self.vault.open_artifact(datapack, record.id, cipher).decode()
                    record = replace(record, text=f"{head}\n{plain}", human=[*record.human, plain])
                except (Shredded, ValueError):
                    pass
            out.append(record)
        return out

    @_locked
    def attribute(self, datapack, agent, meko_id, subjects=(), about_no_one=False) -> None:
        """A reviewer says whom an item is about, after the fact."""
        if bool(subjects) == about_no_one:
            raise ValueError("name the subjects, or say it is about no one, not both")
        self._require_item(datapack, meko_id)
        self._require_active(set(subjects))
        for subject in subjects:
            self.db.run(
                "INSERT INTO item_subjects VALUES (%s, %s, %s) ON CONFLICT DO NOTHING", (datapack, meko_id, subject)
            )
        for table in ("unattributed", "flags"):
            self.db.run(f"DELETE FROM {table} WHERE datapack_id = %s AND meko_id = %s", (datapack, meko_id))

    # -- Meko's self-learning: what is learnt waits as a "learning" until a person keeps it ------

    def learnings(self, datapack) -> list[dict]:
        rows = {r["meko_id"]: r for r in self.db.all(
            "SELECT meko_id, is_lesson FROM items WHERE datapack_id = %s AND deleted_at IS NULL", (datapack,)
        )}
        return [
            {"id": m["id"], "text": m["data"], "agent": m["agent_id"], "lesson": bool(rows.get(m["id"], {}).get("is_lesson"))}
            for m in self.meko.learnings(datapack)
        ]

    @_locked
    def keep(self, datapack, agent, meko_id) -> str:
        """A person approves a learning (Meko's keep-as-memory)."""
        self._require_item(datapack, meko_id)
        if not self.meko.keep(datapack, [meko_id]):
            raise ValueError("not a learning that can be kept")
        self.db.run("UPDATE items SET approved = true WHERE datapack_id = %s AND meko_id = %s", (datapack, meko_id))
        return meko_id

    def review_queue(self, datapack) -> list[dict]:
        """Items a person should look at: undeclared writes, and words of an erased person's name."""
        rows = self.db.all(
            "SELECT meko_id, why FROM ("
            " SELECT datapack_id, meko_id, 'written without saying whom it is about' AS why FROM unattributed"
            " UNION ALL SELECT datapack_id, meko_id, 'holds one word of an erased name' FROM flags"
            ") q JOIN items USING (datapack_id, meko_id) WHERE datapack_id = %s AND deleted_at IS NULL "
            "ORDER BY meko_id, why", (datapack,)
        )
        return [{"id": r["meko_id"], "why": r["why"]} for r in rows]

    # -- reads ----------------------------------------------------------------------------------

    @_locked
    def search(self, datapack, agent, query, subjects=()) -> list[dict]:
        """context_search with a redacted query. Each hit carries the lineage id it came from."""
        safe = self.redact(query, tuple(subjects))[0]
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
            hits.append({"source": "conversation", "id": r["conversation_id"], "text": r["content"]})
        self.token_savings = reply.get("token_savings", {})
        for hit in hits:
            self._seen(datapack, agent, hit["id"])
        return hits

    def _seen(self, datapack: str, agent: str, meko_id: str) -> None:
        self.db.run("INSERT INTO reads (datapack_id, meko_id, agent_id) VALUES (%s, %s, %s)", (datapack, meko_id, agent))

    @_locked
    def memory(self, datapack, agent, meko_id) -> str:
        """One memory's text, by id."""
        self._require_item(datapack, meko_id)
        reply = self.meko.call(
            "memory_get_by_id", datapack_id=datapack, conversation_id=self.thread(datapack, agent), memory_id=meko_id
        )
        self._seen(datapack, agent, meko_id)
        return reply["memory"]

    @_locked
    def trace(self, datapack, agent, conversation_id) -> list[dict]:
        """Another agent's decision trace: its turns with their reasoning and plan."""
        self._require_item(datapack, conversation_id)
        reply = self.meko.rest("GET", f"/datapacks/{datapack}/conversations/{conversation_id}").json()
        self._seen(datapack, agent, conversation_id)
        return reply["data"]["conversation"]["thread"]
