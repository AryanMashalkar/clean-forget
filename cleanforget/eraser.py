"""The eraser agent: find, delete, shred, attack, report."""

import base64
import hashlib
import json
import time
import uuid
from datetime import datetime, timezone

import httpx

from . import pii
from .attacker import attack, record_shingles
from .gateway import Gateway, LeakError, NotActive
from .meko import MekoGone, Record
from .playbook import Playbook

GENESIS = "0" * 64
# Share of an erased text's content words found in a conversation or artifact from which it needs a look:
# Meko's searches reach memories and documents only.
OVERLAP = 0.6
_COMMON = frozenset("about after also asked before been from have into more noted that their them they this "
                    "wants were when will with would your".split())
# Cosine similarity (Meko's embedder) from which an item reads enough like an erased one to need a look.
NEAR = 0.55
# The lower bars for a store an earlier erasure taught us to look at harder (see playbook.py).
WIDE_NEAR, WIDE_OVERLAP = 0.45, 0.4
WIDENED = ", flagged only because an earlier erasure taught the eraser to look wider here"
LIMITATIONS = [
    "Backups, PostgreSQL WAL, filesystem free space (including SQLite free pages in Meko) and any "
    "LLM provider logs are not covered; this report does not claim their deletion.",
    "Keyed hashes of the erased identifiers are kept (unless CF_SUPPRESSION=off) to stop re-ingestion. "
    "This is pseudonymous data: whoever holds the hashes and their key can test or brute-force phone numbers.",
    "'complete' means: nothing linked by lineage or token, matching a registered identifier or name word, "
    "or close in meaning to erased text was found, and every item's writer said whom it is about. A writer "
    "who says 'about no one', or names the wrong subjects, is believed. Personal facts written with none of these (a paraphrase, a nickname, a misspelt "
    "name) cannot be detected.",
    "'exposure' lists what agents were handed through the gateway or what Meko's call log names (memory "
    "searches, kept 90 days). Reads made straight against Meko's other tools, and what an agent did with "
    "the text afterwards, are not in it.",
]


def _sha(body: str) -> str:
    return hashlib.sha256(body.encode()).hexdigest()


def _strength(record: Record, identifiers) -> str | None:
    found = {pii.strength(s, identifiers) for s in record.human}
    found.add(pii.strength(record.agent_id, identifiers))
    return next((level for level in ("strong", "name", "soft", "weak") if level in found), None)


def _content(text: str) -> set[str]:
    return {w.casefold() for w in pii.words(pii.TOKEN.sub(" ", text)) if len(w) >= 4} - _COMMON


def _identifies(record: Record, identifiers, excused) -> bool:
    """A phone or email always does; a full name only in a record not excused from name matches."""
    strength = _strength(record, identifiers)
    return strength == "strong" or (strength == "name" and record.id not in excused)


def theirs_turns(records, lineage, subject, identifiers, excused=frozenset()) -> set[str]:
    """Message ids of the turns of conversations that are about the person."""
    return {
        turn["id"]
        for r in records
        if r.store == "conversation"
        and (r.id in lineage or subject in r.text or _identifies(r, identifiers, excused))
        for turn in json.loads(r.text).get("turns") or []
    }


class Eraser:
    def __init__(self, gateway: Gateway, llm, k_threshold: int = 3, playbook: Playbook | None = None):
        self.gw, self.llm, self.k = gateway, llm, k_threshold
        self.playbook = playbook or Playbook(gateway.meko, "off")
        self.db, self.vault, self.meko = gateway.db, gateway.vault, gateway.meko

    def erase(self, subject: str) -> dict:
        """Erase one subject. Safe to call again: it resumes, or returns the finished report."""
        with self.db.lock(exclusive=True):
            row = self.db.one("SELECT status FROM subjects WHERE id = %s", (subject,))
            if not row:
                raise NotActive("unknown subject")
            if row["status"] == "erased":
                self._file_report(subject)  # in case Meko failed after the key was destroyed
                return self.report(subject)
            return self._erase(subject)

    # -- the journal: what was found survives a failure, so a retry cannot forget it --------------

    def _load(self, subject: str) -> dict:
        row = self.db.one("SELECT state FROM journal WHERE subject_id = %s", (subject,))
        return row["state"] if row else {
            "report_id": str(uuid.uuid4()), "found": {}, "exposure": {}, "near": {}, "history": [], "prints": [], "lessons": {}, "queries": 0,
        }

    def _save(self, subject: str, state: dict) -> None:
        self.db.run(
            "INSERT INTO journal VALUES (%s, %s) ON CONFLICT (subject_id) DO UPDATE SET state = EXCLUDED.state",
            (subject, json.dumps(state)),
        )

    # -- erasure ----------------------------------------------------------------------------------

    def _excused(self, datapack, subject, identifiers) -> set[str]:
        """Items a name alone never deletes: those recorded as another customer's, or all of them while
        another customer's name is the same or holds theirs."""
        others = [r["id"] for r in self.db.all("SELECT id FROM subjects WHERE id <> %s", (subject,))]
        mine = [pii.compact(v) for k, v in identifiers if k == "name"]
        namesake = any(
            s != subject and k == "name" and any(m in pii.compact(v) for m in mine) for s, k, v in self.vault.live()
        )
        if namesake:
            return {r["meko_id"] for r in self.db.all("SELECT meko_id FROM items WHERE datapack_id = %s", (datapack,))} | {
                None  # and whatever lineage does not know
            }
        return self.db.descendants_of(datapack, *others)

    def _erase(self, subject: str) -> dict:
        started = time.monotonic()
        # From here on the gateway refuses new writes about them. A failure leaves 'erasing': retry.
        self.db.run("UPDATE subjects SET status = 'erasing' WHERE id = %s", (subject,))
        identifiers = [(k, v) for _, k, v in self.vault.live(subject)]
        own = {_sha(r["body"]) for r in self.db.all("SELECT body FROM reports")}
        state = self._load(subject)
        if "learned" not in state:  # before looking: what did earlier erasures teach?
            state["learned"] = self.playbook.read()
        records, missing = {}, []
        for datapack in self.db.datapacks():
            try:
                records[datapack] = self.gw.records(datapack)
            except MekoGone:
                missing.append(datapack)
        self._discover(subject, identifiers, records, own, state)
        for datapack in records:
            self._exposure(datapack, state)
        self._save(subject, state)  # before anything is deleted
        for datapack in records:
            self._delete(datapack, subject, identifiers, records, state)
            self._forget_queries(datapack, subject, identifiers, state)
            self._save(subject, state)
        # Everything in their lineage, whether or not an export showed it, in datapacks now missing too.
        for datapack in self.db.datapacks():
            self.vault.destroy_artifact_keys(datapack, self.db.descendants_of(datapack, subject))

        not_deletable, review = [], []
        for datapack in records:
            left, maybe = self._check(datapack, subject, identifiers, own, state)
            not_deletable += left
            review += maybe
        excused = set().union(*(self._excused(d, subject, identifiers) for d in records))
        result = attack(
            self.meko, list(records), identifiers, subject, frozenset(state["prints"]), self.vault.fingerprint, own,
            read=self.gw.records, excused=excused,
        )
        for entry in state["found"].values():
            entry.setdefault("action", "not verified: datapack gone")  # it vanished between two attempts
            if entry["store"] == "artifact" and entry["datapack"] in records:
                harmless = entry["action"] == "shredded (encrypted)"
                not_deletable.append(
                    {"datapack": entry["datapack"], "id": entry["id"],
                     "what": "artifact: this Meko build has no artifact_delete",
                     "remedy": "none needed, ciphertext" if harmless else "DELETE /datapacks/{datapack}",
                     "harmless": harmless}
                )
        not_deletable += [n for n in state["history"] if n["datapack"] in self.db.datapacks()]
        report = {
            "cf_report": 1,
            "report_id": state["report_id"],
            "subject": subject,
            "erased_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "status": None,
            "found": list(state["found"].values()),
            "exposure": sorted(state.get("exposure", {}).values(), key=lambda e: (e["agent"], e["item"])),
            "lessons": list(state["lessons"].values()),
            "not_deletable": not_deletable,
            "needs_review": review,
            "datapacks_missing": missing,  # not verified: Meko no longer has them
            "context_gap_queries_deleted": state["queries"],
            "memory_extractor": self.meko.extractor(),
            "learned": {**state["learned"], "extra_for_review": sum(r["why"].endswith(WIDENED) for r in review)},
            "attack": result,
            "duration_seconds": round(time.monotonic() - started, 3),
            "limitations": LIMITATIONS,
            "key": "destroyed: tokens for this subject, and the artifacts marked shredded, can no longer be resolved",
        }
        report["status"] = self._status(report)
        sealed = self._seal(subject, report)
        self._learn(report)
        return sealed

    def _learn(self, report: dict) -> None:
        """Record in Meko where this person's data was: kinds only, nothing about them."""
        derived = set()
        for entry in report["found"]:
            rows = self.db.all(
                "SELECT i.kind FROM item_parents p JOIN items i ON i.meko_id = p.parent_id "
                "WHERE p.datapack_id = %s AND p.meko_id = %s", (entry["datapack"], entry["id"])
            )
            derived |= {(r["kind"], entry["store"]) for r in rows}
        self.playbook.observe([(e["store"], tuple(e["found_by"])) for e in report["found"]], derived)

    @staticmethod
    def _status(report: dict) -> str:
        attacked = report["attack"]
        if attacked["recovered"] or any(not n["harmless"] for n in report["not_deletable"]):
            return "incomplete"
        open_ = ("needs_review", "datapacks_missing")
        if any(report[k] for k in open_) or attacked["suspected_copies"] or attacked["weak"]:
            return "needs_review"
        return "complete"

    def _lessons(self, datapack: str) -> set[str]:
        rows = self.db.all("SELECT meko_id FROM items WHERE datapack_id = %s AND is_lesson", (datapack,))
        return {r["meko_id"] for r in rows}

    def _discover(self, subject, identifiers, records, own, state) -> None:
        """Note every record to remove, and keyed hashes of its wording."""
        prints, boilerplate = set(state["prints"]), set()
        everyone_else = [r["id"] for r in self.db.all("SELECT id FROM subjects WHERE id <> %s", (subject,))]
        for datapack, found in records.items():
            turns = self._adopt_extracted(datapack, found)
            lineage = self.db.descendants_of(datapack, subject)
            theirs = self.db.descendants_of(datapack, *everyone_else)
            lessons = self._lessons(datapack)
            excused = self._excused(datapack, subject, identifiers) - lineage
            their_turns = theirs_turns(found, lineage, subject, identifiers, excused)
            for record in found:
                if record.sha256 in own:
                    continue
                methods = [
                    name
                    for name, hit in (
                        ("lineage", record.id in lineage),
                        ("token", subject in record.text),
                        ("identifier", _identifies(record, identifiers, excused)),
                        ("source turn", turns.get(record.id) in their_turns),
                    )
                    if hit
                ]
                hashes = {self.vault.fingerprint(s) for s in record_shingles(record)}
                if not methods:
                    # Wording that other customers' own records also use is boilerplate, not a copy.
                    if record.id in theirs:
                        boilerplate |= hashes
                    continue
                state["found"].setdefault(
                    f"{datapack}/{record.store}/{record.id}",
                    {"datapack": datapack, "store": record.store, "id": record.id, "found_by": methods},
                )
                # A derived artifact's wording is its parents' and the brand's: not a fingerprint of them.
                derived = record.store == "artifact" and self.db.one(
                    "SELECT 1 AS yes FROM item_parents WHERE datapack_id = %s AND meko_id = %s", (datapack, record.id)
                )
                if record.id not in lessons and not derived:
                    prints |= hashes
                # Meko keeps a deleted memory's old values in its history, with no API to remove them.
                if record.store in ("memory", "promoted") and "identifier" in methods:
                    note = {"datapack": datapack, "id": record.id,
                            "what": "memory history holds identifiers written in clear, around or before the gateway",
                            "remedy": "DELETE /datapacks/{datapack}", "harmless": False}
                    if note not in state["history"]:
                        state["history"].append(note)
        state["prints"] = sorted(prints - boilerplate)
        for datapack, found in records.items():
            self._sweep(datapack, subject, identifiers, found, state)

    def _adopt_extracted(self, datapack, records) -> dict:
        """Meko's memory extractor writes memories on its own, naming the turn each came from
        (meko_message_id). Those from a conversation in the lineage become its children. Returns
        {memory id: source message id}."""
        conversation_of = {
            turn["id"]: record.id
            for record in records if record.store == "conversation"
            for turn in json.loads(record.text).get("turns") or []
        }
        known = {r["meko_id"] for r in self.db.all("SELECT meko_id FROM items WHERE datapack_id = %s", (datapack,))}
        sources = {}
        for record in records:
            if record.store not in ("memory", "promoted"):
                continue
            row = json.loads(record.text)
            metadata = row.get("metadata") or {}
            message = metadata.get("meko_message_id")
            # A promoted memory carries the extractor's mark in "source" instead of its metadata.
            source = metadata.get("meko_source") or row.get("source")
            if source != "extract" or message not in conversation_of:
                continue
            sources[record.id] = message
            if record.id not in known and conversation_of[message] in known:
                self.db.add_item(
                    datapack, record.id, record.store, record.agent_id or "extractor",
                    parents=[conversation_of[message]],
                )
        return sources

    def _sweep(self, datapack, subject, identifiers, records, state) -> None:
        """Semantic sweep, before anything is deleted: search Meko with the wording of the person's own
        items, and note what reads much like it. Only ids are kept, so a retry still has them."""
        direct = {
            r["meko_id"]
            for r in self.db.all(
                "SELECT meko_id FROM item_subjects WHERE datapack_id = %s AND subject_id = %s", (datapack, subject)
            )
        }
        everyone_else = [r["id"] for r in self.db.all("SELECT id FROM subjects WHERE id <> %s", (subject,))]
        others = self.db.descendants_of(datapack, *everyone_else)
        found = {e["id"] for e in state["found"].values() if e["datapack"] == datapack}
        mine = [r for r in records if r.id in found and (
            r.id in direct or subject in r.text or _strength(r, identifiers) in ("strong", "name")
        )]
        texts = set()
        for text in (s for r in mine for s in r.human):
            text = pii.TOKEN.sub(" ", text)
            for kind, value in identifiers:
                parts = pii.name_parts(value) if kind == "name" else []
                for k, v in [(kind, value), *(("part", p) for p in parts)]:
                    text = pii.matcher(k, v).sub(" ", text)
                if kind == "email" and (alone := pii.handle_matcher(value)):
                    text = alone.sub(" ", text)
            if len(pii.words(text)) >= 5:
                texts.add(text[:1000])
        # Their own notes go, and what is recorded as derived from other people is about those people.
        # Lessons are compared all the same: they stay, and are where a paraphrase would hide.
        lessons = self._lessons(datapack)
        skip = (found | others) - lessons
        widen = set(state["learned"]["widen"])
        wider = state.setdefault("wider", [])  # flagged only because of a learning

        def passes(store, key, score, bar, low) -> bool:
            if score >= bar:
                return True
            if store in widen and score >= low:
                if key not in wider:
                    wider.append(key)
                return True
            return False

        conversation = uuid.uuid4().hex
        near = state.setdefault("near", {})
        others_text = [r for r in records if r.store in ("conversation", "artifact") and r.id not in skip]
        for text in texts:
            mine_words = _content(text)
            for record in others_text:
                shared = mine_words & _content(" ".join(record.human))
                key = f"{datapack}/{record.id}"
                share = len(shared) / len(mine_words) if len(shared) >= 3 else 0
                if passes(record.store, key, share, OVERLAP, WIDE_OVERLAP):
                    overlap = state.setdefault("overlap", {})
                    overlap[key] = max(round(share, 2), overlap.get(key, 0))
            for tool, extra in (("memory_search", {"agent_id": "eraser"}), ("knowledgebase_search", {})):
                hits = self.meko.call(
                    tool, unrecorded=True, datapack_id=datapack, conversation_id=conversation, query=text, **extra
                ).get("results") or []
                for hit in hits:
                    if tool == "memory_search":
                        item, score = hit["id"], hit.get("raw_similarity_score", hit.get("score", 0))
                        store = "memory"
                    else:
                        promoted = (hit.get("metadata_filters") or {}).get("memory_id")
                        item, score = promoted or hit["document_id"], 1 - hit.get("distance", 1)
                        store = "promoted" if promoted else "knowledge"
                    key = f"{datapack}/{item}"
                    if item not in skip and passes(store, key, score, NEAR, WIDE_NEAR):
                        near[key] = max(round(score, 3), near.get(key, 0))

    def _exposure(self, datapack, state) -> None:
        """Which agents were handed one of the found items: from Meko's call log and the gateway's own."""
        stores = {e["id"]: e["store"] for e in state["found"].values() if e["datapack"] == datapack}
        seen = [
            (call["agent_id"], item, "meko call log: " + call["tool"], call["at"][:19])
            for call in self.meko.calls(datapack)
            for step in call.get("steps") or []
            for item in step.get("ids") or []
        ]
        seen += [
            (r["agent_id"], r["meko_id"], "gateway", r["at"].astimezone(timezone.utc).isoformat()[:19])
            for r in self.db.all("SELECT * FROM reads WHERE datapack_id = %s", (datapack,))
        ]
        exposure = state.setdefault("exposure", {})
        for agent, item, via, at in sorted(seen, key=lambda s: s[3]):
            if item not in stores or agent in ("eraser", "attacker"):
                continue
            entry = exposure.setdefault(
                f"{datapack}/{agent}/{item}",
                {"agent": agent, "datapack": datapack, "item": item, "store": stores[item],
                 "via": [], "first_seen": at, "last_seen": at},
            )
            entry["first_seen"], entry["last_seen"] = min(entry["first_seen"], at), max(entry["last_seen"], at)
            if via not in entry["via"]:
                entry["via"].append(via)

    def _delete(self, datapack, subject, identifiers, packs, state) -> None:
        records = packs[datapack]
        everywhere = [r for found in packs.values() for r in found]  # a lesson's sources may be elsewhere
        present = {(r.store, r.id): r for r in records}
        lessons = self._lessons(datapack)
        for entry in state["found"].values():
            if entry["datapack"] != datapack or "action" in entry:
                continue
            record = present.get((entry["store"], entry["id"]))
            if record and record.id in lessons and self._keep_lesson(datapack, subject, record, identifiers, everywhere, state):
                entry["action"] = "kept (lesson)"
            elif record and not self.meko.delete(datapack, record, self.gw.thread(datapack, "eraser")):
                if record.store == "artifact":
                    self.vault.destroy_artifact_keys(datapack, [record.id])
                shredded = self.vault.artifact_shredded(datapack, record.id)
                entry["action"] = "shredded (encrypted)" if shredded else "not deletable"
                if shredded:  # nothing may be derived from it any more
                    self.db.run(
                        "UPDATE items SET deleted_at = now() WHERE datapack_id = %s AND meko_id = %s",
                        (datapack, record.id),
                    )
            else:  # deleted now, or by an earlier attempt
                entry["action"] = "deleted"
                self.db.run(
                    "UPDATE items SET deleted_at = now() WHERE datapack_id = %s AND meko_id = %s",
                    (datapack, entry["id"]),
                )
            self._save(subject, state)

    def _check(self, datapack, subject, identifiers, own, state) -> tuple[list, list]:
        """Read the datapack again: what is still there, and what cannot be accounted for."""
        known = {r["meko_id"] for r in self.db.all("SELECT meko_id FROM items WHERE datapack_id = %s", (datapack,))}
        mentioned = {
            r["meko_id"]
            for r in self.db.all(
                "SELECT w.meko_id FROM weak_mentions w JOIN items i USING (datapack_id, meko_id) "
                "WHERE w.datapack_id = %s AND w.subject_id = %s AND i.deleted_at IS NULL",
                (datapack, subject),
            )
        }
        undeclared = {
            r["meko_id"]
            for r in self.db.all("SELECT meko_id FROM unattributed WHERE datapack_id = %s", (datapack,))
        }
        lineage = self.db.descendants_of(datapack, subject)
        lessons = self._lessons(datapack)
        excused = self._excused(datapack, subject, identifiers) - lineage
        left, review = [], []
        for record in self.gw.records(datapack):
            if record.sha256 in own:
                continue
            entry = {"datapack": datapack, "store": record.store, "id": record.id}
            strength = _strength(record, identifiers)
            theirs = record.id in lineage and record.id not in lessons
            if record.store != "artifact" and (
                subject in record.text or _identifies(record, identifiers, excused)
                or (strength in ("soft", "name") and theirs)
            ):
                left.append(
                    {"datapack": datapack, "id": record.id, "what": f"{record.store} still present after deletion",
                     "remedy": "DELETE /datapacks/{datapack}", "harmless": False}
                )
            elif record.id not in known:
                review.append({**entry, "why": "not in lineage: written around the gateway, or a write that failed"})
            elif strength == "name":
                review.append({**entry, "why": "holds their name, but may be about someone else with it"})
            elif strength == "soft":
                review.append({**entry, "why": "holds their address or id, but nothing else ties it to them"})
            elif record.id in mentioned or strength == "weak":
                review.append({**entry, "why": "holds one word of the name, or their address or id: may be about them"})
            elif f"{datapack}/{record.id}" in state.get("near", {}):
                score = state["near"][f"{datapack}/{record.id}"]
                why = f"reads much like erased text (similarity {score})"
                if score < NEAR:
                    why = f"reads somewhat like erased text (similarity {score}){WIDENED}"
                review.append({**entry, "why": why})
            elif f"{datapack}/{record.id}" in state.get("overlap", {}):
                share = state["overlap"][f"{datapack}/{record.id}"]
                why = f"reads much like erased text (shares {share:.0%} of its words)"
                if f"{datapack}/{record.id}" in state.get("wider", []) and share < OVERLAP:
                    why = f"reads somewhat like erased text (shares {share:.0%} of its words){WIDENED}"
                review.append({**entry, "why": why})
            elif record.id in undeclared:
                review.append({**entry, "why": "written without saying whom it is about"})
        return left, review

    def _keep_lesson(self, datapack, subject, record, identifiers, records, state) -> bool:
        """A lesson stays word for word only if it is an aggregate of enough others and holds nothing of
        this person. Otherwise it may be derived again from the others' notes alone, or is deleted."""
        entry = state["lessons"].get(record.id)
        if entry and "action" in entry:
            return entry["action"] == "kept"
        data = json.loads(record.text)
        text = data.get("text") or data.get("memory") or ""
        others = self.db.contributors(record.id, subject)
        prints = set(state["prints"])

        def clean(candidate: str) -> bool:
            return (
                bool(candidate)
                and not pii.TOKEN.search(candidate)
                and not pii.mentions(candidate, identifiers)
                and not {self.vault.fingerprint(s) for s in record_shingles(Record("", "", "", [candidate]))} & prints
            )

        entry = state["lessons"][record.id] = {"id": record.id, "other_contributors": others, "k": self.k}
        about_them = self.db.one(
            "SELECT 1 AS yes FROM item_subjects WHERE datapack_id = %s AND meko_id = %s AND subject_id = %s",
            (datapack, record.id, subject),
        )
        if others >= self.k and not about_them and clean(text):
            entry["action"] = "kept"
            return True
        safe, sources = "", []
        if others >= self.k:
            parents = {
                r["parent_id"]
                for r in self.db.all(
                    "SELECT parent_id FROM item_parents WHERE datapack_id = %s AND meko_id = %s", (datapack, record.id)
                )
            }
            gone = {e["id"] for e in state["found"].values()}
            survivors = [r for r in records if r.id in parents - gone and r.store in ("memory", "promoted")]
            sources = [r.id for r in survivors]
            try:
                if survivors:
                    # The old wording is never given to the model, so nothing of it can come through.
                    written = self.llm.lesson([json.loads(r.text)["text"] for r in survivors])
                    if clean(written):
                        safe = self.gw.redact(written)[0]
            except (LeakError, httpx.HTTPError):
                safe = ""  # a model that fails or leaks never blocks an erasure: the lesson goes
        if safe:
            conversation = self.gw.thread(datapack, "eraser")
            new = self.meko.call(
                "memory_add", datapack_id=datapack, agent_id="eraser", conversation_id=conversation, text=safe
            )["results"][0]["id"]
            self.db.add_item(datapack, new, "memory", "eraser", parents=sources, lesson=True)
            if record.store == "promoted":
                self.meko.call(
                    "memory_promote", datapack_id=datapack, agent_id="eraser",
                    conversation_id=conversation, memory_ids=[new],
                )
                self.db.run("UPDATE items SET kind = 'promoted' WHERE datapack_id = %s AND meko_id = %s", (datapack, new))
            # Machine-written wording waits in Meko's learnings queue for a person, even if the old one was kept.
            waiting = record.store != "promoted"
            entry.update(action="rewritten", replacement=new, awaiting_review=waiting)
        else:
            entry["action"] = "deleted"
        return False

    def _forget_queries(self, datapack, subject, identifiers, state) -> None:
        for question in self.meko.questions(datapack):
            if subject in question["query"] or pii.strength(question["query"], identifiers) in ("strong", "name", "soft"):
                for conversation in question["conversations"] or [""]:
                    state["queries"] += self.meko.forget_asks(datapack, conversation)

    # -- reports ----------------------------------------------------------------------------------

    def _seal(self, subject: str, report: dict) -> dict:
        sealed = {}

        def record(conn):
            sealed.update(self._append(conn, subject, report))
            conn.execute("DELETE FROM journal WHERE subject_id = %s", (subject,))

        # One transaction: there is never a destroyed key without its report.
        self.vault.shred(subject, then=record)
        self._file_report(subject)
        return {**report, **sealed}

    @staticmethod
    def _append(conn, subject: str, report: dict) -> dict:
        """Add a report to the hash chain."""
        body = json.dumps(report, sort_keys=True, separators=(",", ":"))
        row = conn.execute("SELECT hash FROM reports ORDER BY seq DESC LIMIT 1").fetchone()
        prev = row["hash"] if row else GENESIS
        conn.execute(
            "INSERT INTO reports (subject_id, body, prev_hash, hash) VALUES (%s, %s, %s, %s)",
            (subject, body, prev, _sha(prev + body)),
        )
        return {"hash": _sha(prev + body), "prev_hash": prev}

    def resolve(self, subject: str, item: str, decision: str) -> dict:
        """A person settles one item the report sent to review: "keep" (it is not about the erased
        person) or "delete". A new report saying so is added to the chain; the old one stays."""
        if decision not in ("keep", "delete"):
            raise ValueError('decision is "keep" or "delete"')
        with self.db.lock(exclusive=True):
            report = self.report(subject)
            report.pop("hash"), report.pop("prev_hash")
            attacked = report["attack"]
            listed = [report["needs_review"], attacked["suspected_copies"], attacked["weak"]]
            entry = next((e for entries in listed for e in entries if e.get("id") == item), None)
            if not entry:
                raise ValueError("that item is not waiting for review in this report")
            datapack = entry["datapack"]
            derived = []
            if decision == "delete":  # it was about them after all: so is whatever was made from it
                derived = self._remove(subject, datapack, item)
            for entries in listed:
                before = len(entries)
                entries[:] = [e for e in entries if e.get("id") != item]
                # Hits with no id are searches echoing records: they go with the last record.
                if len(entries) < before and not any("id" in e for e in entries):
                    entries.clear()
            waiting = {e.get("id") for e in report["needs_review"]}
            report["needs_review"] += [d for d in derived if d["id"] not in waiting]
            report.setdefault("reviews", []).append(
                {"datapack": datapack, "id": item, "decision": decision,
                 "at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
            )
            report["status"] = self._status(report)
            with self.db.connect() as conn:
                sealed = self._append(conn, subject, report)
            self._file_report(subject)
            if decision == "delete":
                self.playbook.confirmed(entry.get("store") or entry.get("where"))
            return {**report, **sealed}

    def _remove(self, subject: str, datapack: str, item: str) -> list[dict]:
        """Delete a reviewed item. Artifacts made from it lose their keys; other things made from it
        are returned, to be reviewed in their turn."""
        record = next((r for r in self.meko.records(datapack) if r.id == item), None)
        if record and not self.meko.delete(datapack, record, self.gw.thread(datapack, "eraser")):
            self.vault.destroy_artifact_keys(datapack, [item])
            if not self.vault.artifact_shredded(datapack, item):
                raise ValueError("this cannot be deleted on its own: delete its datapack")
        self.db.run("UPDATE items SET deleted_at = now() WHERE datapack_id = %s AND meko_id = %s", (datapack, item))
        # Recorded, so that it stays true of anything derived along this chain.
        self.db.run(
            "INSERT INTO item_subjects SELECT datapack_id, meko_id, %s FROM items WHERE datapack_id = %s "
            "AND meko_id = %s ON CONFLICT DO NOTHING", (subject, datapack, item)
        )
        made = self.db.all(  # from this item only, in any datapack
            "WITH RECURSIVE tree(id) AS (SELECT %(i)s::text UNION SELECT p.meko_id FROM item_parents p "
            "JOIN tree t ON p.parent_id = t.id) SELECT datapack_id, meko_id, kind, deleted_at, is_lesson "
            "FROM items WHERE meko_id <> %(i)s AND meko_id IN (SELECT id FROM tree)", {"i": item}
        )
        for row in made:
            self.vault.destroy_artifact_keys(row["datapack_id"], [row["meko_id"]])
        return [
            {"datapack": row["datapack_id"], "store": row["kind"], "id": row["meko_id"],
             "why": "made from an item deleted at review"}
            for row in made if row["kind"] != "artifact" and not row["deleted_at"] and not row["is_lesson"]
        ]

    def _file_report(self, subject: str) -> None:
        """Keep a copy of the report in Meko, once."""
        row = self.db.one("SELECT body FROM reports WHERE subject_id = %s ORDER BY seq DESC LIMIT 1", (subject,))
        if not row:
            return
        body = row["body"]
        for datapack in reversed(self.db.datapacks("customer")):
            try:
                records = self.meko.records(datapack)
            except MekoGone:
                continue
            if not any(r.sha256 == _sha(body) for r in records):
                reply = self.meko.call(
                    "artifact_put", datapack_id=datapack, agent_id="eraser",
                    conversation_id=self.gw.thread(datapack, "eraser"),
                    filename=f"erasure-report-{json.loads(body)['report_id']}.json", content_type="application/json",
                    content_base64=base64.b64encode(body.encode()).decode(),
                )
                self.db.add_item(datapack, reply["artifact_id"], "artifact", "eraser")
            return

    def report(self, subject: str) -> dict:
        row = self.db.one(
            "SELECT body, hash, prev_hash FROM reports WHERE subject_id = %s ORDER BY seq DESC LIMIT 1", (subject,)
        )
        if not row:
            raise NotActive("no report for this subject")
        return {**json.loads(row["body"]), "hash": row["hash"], "prev_hash": row["prev_hash"]}

    def verify_chain(self) -> dict:
        prev, count = GENESIS, 0
        for row in self.db.all("SELECT seq, body, prev_hash, hash FROM reports ORDER BY seq"):
            if row["prev_hash"] != prev or _sha(prev + row["body"]) != row["hash"]:
                return {"valid": False, "broken_at": row["seq"]}
            prev, count = row["hash"], count + 1
        return {"valid": True, "reports": count, "head": prev}
