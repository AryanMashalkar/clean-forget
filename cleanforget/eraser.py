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
from .meko import Record

GENESIS = "0" * 64
LIMITATIONS = [
    "Backups, PostgreSQL WAL, filesystem free space (including SQLite free pages in Meko) and any "
    "LLM provider logs are not covered; this report does not claim their deletion.",
    "Keyed hashes of the erased identifiers are kept (unless CF_SUPPRESSION=off) to stop re-ingestion. "
    "This is pseudonymous data: whoever holds the hashes and their key can test or brute-force phone numbers.",
    "Personal facts written without any registered identifier and without lineage cannot be detected.",
]


class Eraser:
    def __init__(self, gateway: Gateway, llm, k_threshold: int = 3):
        self.gw, self.llm, self.k = gateway, llm, k_threshold
        self.db, self.vault, self.meko = gateway.db, gateway.vault, gateway.meko

    def erase(self, subject: str) -> dict:
        """Erase one subject. Safe to call again: a finished erasure returns its report."""
        with self.db.lock(exclusive=True):
            row = self.db.one("SELECT status FROM subjects WHERE id = %s", (subject,))
            if not row:
                raise NotActive("unknown subject")
            if row["status"] == "erased":
                return self.report(subject)
            return self._erase(subject)

    def _erase(self, subject: str) -> dict:
        started = time.monotonic()
        # From here on the gateway refuses new writes about them. A failure leaves 'erasing': retry.
        self.db.run("UPDATE subjects SET status = 'erasing' WHERE id = %s", (subject,))
        identifiers = [(k, v) for _, k, v in self.vault.live(subject)]
        report = {
            "cf_report": 1,
            "report_id": str(uuid.uuid4()),
            "subject": subject,
            "erased_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "found": [],
            "lessons": [],
            "not_deletable": [],
            "context_gap_queries_deleted": 0,
        }
        fingerprints: set = set()
        boilerplate: set = set()
        datapacks = self.db.datapacks()
        for datapack in datapacks:
            fingerprints |= self._erase_datapack(datapack, subject, identifiers, report, boilerplate)
        fingerprints -= boilerplate
        # Attack while the identifiers are still to hand: if anything here fails, a retry has them.
        result = attack(self.meko, datapacks, identifiers, subject, frozenset(fingerprints))
        # An artifact that cannot be deleted is fine only if it is ciphertext under the destroyed key.
        unsafe = [n for n in report["not_deletable"] if not n["harmless"]]
        report["attack"] = result
        report["status"] = (
            "incomplete" if result["recovered"] or unsafe else "needs_review" if result["suspected_copies"] else "complete"
        )
        report["duration_seconds"] = round(time.monotonic() - started, 3)
        report["limitations"] = LIMITATIONS
        report["key"] = "destroyed: tokens and encrypted artifacts for this subject can no longer be resolved"
        return self._seal(subject, report)

    def _erase_datapack(self, datapack, subject, identifiers, report, boilerplate) -> set:
        records = self.meko.records(datapack)
        lineage = self.db.descendants_of(datapack, subject)
        targets: list[tuple[Record, list[str]]] = []
        for record in records:
            methods = [
                name
                for name, hit in (
                    ("lineage", record.id in lineage),
                    ("token", subject in record.text),
                    ("identifier", pii.mentions(record.text, identifiers)),
                )
                if hit
            ]
            # Our own reports name the pseudonym on purpose.
            if methods and '"cf_report"' not in record.text:
                targets.append((record, methods))
        lessons = {
            r["meko_id"]
            for r in self.db.all("SELECT meko_id FROM items WHERE datapack_id = %s AND is_lesson", (datapack,))
        }
        fingerprints: set = set()
        for record, _ in targets:
            if record.id not in lessons:
                fingerprints |= record_shingles(record.text)
        # Wording that other customers' own records also use is boilerplate, not a copy of this one.
        theirs = {
            r["meko_id"]
            for r in self.db.all(
                "SELECT meko_id FROM item_subjects WHERE datapack_id = %s AND subject_id <> %s", (datapack, subject)
            )
        }
        aimed = {record.id for record, _ in targets}
        for record in records:
            if record.id in theirs and record.id not in aimed:
                boilerplate |= record_shingles(record.text)
                fingerprints -= record_shingles(record.text)
        for record, methods in targets:
            entry = {"datapack": datapack, "store": record.store, "id": record.id, "found_by": methods}
            report["found"].append(entry)
            if record.id in lessons and self._keep_lesson(datapack, subject, record, methods, identifiers, fingerprints, report):
                entry["action"] = "kept (lesson)"
                continue
            if self.meko.delete(datapack, record, self.gw.thread(datapack, "eraser")):
                entry["action"] = "deleted"
                self.db.run(
                    "UPDATE items SET deleted_at = now() WHERE datapack_id = %s AND meko_id = %s", (datapack, record.id)
                )
                # Meko keeps a deleted memory's old values in its history, with no API to remove them.
                if record.store in ("memory", "promoted") and "identifier" in methods:
                    report["not_deletable"].append(
                        {"id": record.id, "what": "memory history holds identifiers written in clear, around or before the gateway",
                         "remedy": "datapack_delete", "harmless": False}
                    )
            else:
                encrypted = "\nCFENC1:" in record.text
                entry["action"] = "shredded (encrypted)" if encrypted else "not deletable"
                report["not_deletable"].append(
                    {"id": record.id, "what": "artifact: this Meko build has no artifact_delete",
                     "remedy": "none needed, ciphertext" if encrypted else "datapack_delete", "harmless": encrypted}
                )
        self._forget_queries(datapack, subject, identifiers, report)
        left = [
            r for r in self.meko.records(datapack)
            if r.store != "artifact" and '"cf_report"' not in r.text
            and (subject in r.text or pii.mentions(r.text, identifiers))
        ]
        report["not_deletable"] += [
            {"id": r.id, "what": f"{r.store} still present after deletion", "remedy": "retry", "harmless": False}
            for r in left
        ]
        return fingerprints

    def _keep_lesson(self, datapack, subject, record, methods, identifiers, fingerprints, report) -> bool:
        """A lesson stays only with no subject data and enough other contributors; else it may be rewritten."""
        data = json.loads(record.text)
        text = data.get("text") or data.get("memory") or ""
        others = self.db.contributors(datapack, record.id, subject)

        def clean(candidate: str) -> bool:
            return (
                bool(candidate)
                and not pii.TOKEN.search(candidate)
                and not pii.mentions(candidate, identifiers)
                and not record_shingles(json.dumps({"text": candidate})) & fingerprints
            )

        entry = {"id": record.id, "other_contributors": others, "k": self.k}
        report["lessons"].append(entry)
        if others >= self.k and clean(text) and "identifier" not in methods:
            self.db.run(
                "DELETE FROM item_subjects WHERE datapack_id = %s AND meko_id = %s AND subject_id = %s",
                (datapack, record.id, subject),
            )
            entry["action"] = "kept"
            return True
        safe = ""
        if others >= self.k:
            try:
                rewritten = self.llm.rewrite(text, subject)
                if clean(rewritten) and rewritten != text:
                    safe, _ = self.gw.redact(rewritten)
            except (LeakError, httpx.HTTPError):
                safe = ""  # a model that fails or leaks never blocks an erasure: the lesson goes
        if safe:
            new = self.meko.call(
                "memory_add", datapack_id=datapack, agent_id="eraser",
                conversation_id=self.gw.thread(datapack, "eraser"), text=safe,
            )["results"][0]["id"]
            keep = [
                r["subject_id"]
                for r in self.db.all(
                    "SELECT subject_id FROM item_subjects WHERE datapack_id = %s AND meko_id = %s AND subject_id <> %s",
                    (datapack, record.id, subject),
                )
            ]
            self.db.add_item(datapack, new, "memory", "eraser", keep, lesson=True)
            if record.store == "promoted":
                self.meko.call(
                    "memory_promote", datapack_id=datapack, agent_id="eraser",
                    conversation_id=self.gw.thread(datapack, "eraser"), memory_ids=[new],
                )
                self.db.run("UPDATE items SET kind = 'promoted' WHERE datapack_id = %s AND meko_id = %s", (datapack, new))
            entry.update(action="rewritten", replacement=new)
        else:
            entry["action"] = "deleted"
        return False

    def _forget_queries(self, datapack, subject, identifiers, report) -> None:
        for question in self.meko.questions(datapack):
            if subject in question["query"] or pii.mentions(question["query"], identifiers):
                for conversation in question["conversations"] or [""]:
                    report["context_gap_queries_deleted"] += self.meko.forget_asks(datapack, conversation)

    # -- reports ----------------------------------------------------------------------------------

    def _seal(self, subject: str, report: dict) -> dict:
        body = json.dumps(report, sort_keys=True, separators=(",", ":"))
        sealed = {}

        def record(conn):
            row = conn.execute("SELECT hash FROM reports ORDER BY seq DESC LIMIT 1").fetchone()
            sealed["prev"] = row["hash"] if row else GENESIS
            sealed["hash"] = hashlib.sha256((sealed["prev"] + body).encode()).hexdigest()
            conn.execute(
                "INSERT INTO reports (subject_id, body, prev_hash, hash) VALUES (%s, %s, %s, %s)",
                (subject, body, sealed["prev"], sealed["hash"]),
            )

        # One transaction: there is never a destroyed key without its report.
        self.vault.shred(subject, then=record)
        digest, prev = sealed["hash"], sealed["prev"]
        for datapack in self.db.datapacks("customer")[-1:]:
            self.meko.call(
                "artifact_put", datapack_id=datapack, agent_id="eraser",
                conversation_id=self.gw.thread(datapack, "eraser"),
                filename=f"erasure-report-{report['report_id']}.json", content_type="application/json",
                content_base64=base64.b64encode(body.encode()).decode(),
            )
        return {**report, "hash": digest, "prev_hash": prev}

    def report(self, subject: str) -> dict:
        row = self.db.one("SELECT body, hash, prev_hash FROM reports WHERE subject_id = %s", (subject,))
        if not row:
            raise NotActive("no report for this subject")
        return {**json.loads(row["body"]), "hash": row["hash"], "prev_hash": row["prev_hash"]}

    def verify_chain(self) -> dict:
        prev, count = GENESIS, 0
        for row in self.db.all("SELECT seq, body, prev_hash, hash FROM reports ORDER BY seq"):
            if row["prev_hash"] != prev or hashlib.sha256((prev + row["body"]).encode()).hexdigest() != row["hash"]:
                return {"valid": False, "broken_at": row["seq"]}
            prev, count = row["hash"], count + 1
        return {"valid": True, "reports": count, "head": prev}
