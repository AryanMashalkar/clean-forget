"""The eraser's self-learning, kept in Meko: where personal data turned up, and where to look wider.

A learning is a Meko memory in a datapack of its own. Its text and metadata are put together only from
the words listed here (store kinds, how a record was found, how records are derived from each other),
never from a record, an identifier or an id, so no personal data can get into one.

What a later erasure does with them: in a store where an earlier one found their data with no recorded
link, or a person confirmed at review that a swept record was about them, its wording sweep uses lower
thresholds. That only sends more records to a person; it never deletes anything by itself. The eraser
already reads every record of every store, so learnings cannot and do not widen what is read.
"""

import json
import uuid

import httpx

from .meko import Meko, MekoError

STORES = ("memory", "promoted", "conversation", "knowledge", "artifact")
METHODS = ("lineage", "token", "identifier", "source turn")
MARK = "erasure-learning"
_QUERY = "Erasure learning: where personal data was found"


class Playbook:
    def __init__(self, meko: Meko, name: str):
        self.meko, self.name, self._id = meko, name, None

    def _datapack(self) -> str:
        """The learnings datapack, found in Meko by its name, or created."""
        if not self._id:
            def find():
                rows = self.meko.call("datapack_list", conversation_id=uuid.uuid4().hex, query=self.name)
                return next((r["datapack_id"] for r in rows if r["datapack_name"] == self.name), None)

            self._id = find()
            if not self._id:
                try:
                    self._id = self.meko.create_datapack(self.name, uuid.uuid4().hex)
                except MekoError:
                    self._id = find()  # another process made it first
                    if not self._id:
                        raise
        return self._id

    def read(self) -> dict:
        """{"read": learnings retrieved, "widen": stores to sweep wider}, or {"error": ...}."""
        if self.name == "off":
            return {"read": 0, "widen": []}
        try:
            hits = self.meko.call(
                "memory_search", unrecorded=True, datapack_id=self._datapack(), agent_id="eraser",
                conversation_id=uuid.uuid4().hex, query=_QUERY, limit=200,
                filters=json.dumps({"cf": MARK}),
            ).get("results") or []
        except (MekoError, httpx.HTTPError, KeyError, TypeError, ValueError, AttributeError):  # or a reply of another shape
            self._id = None
            return {"read": 0, "widen": [], "error": "learnings could not be read from Meko"}
        widen = {s for h in hits for s in str((h.get("metadata") or {}).get("widen", "")).split(",")}
        return {"read": len(hits), "widen": [s for s in STORES if s in widen]}

    def observe(self, found: list[tuple[str, tuple[str, ...]]], derived: set[tuple[str, str]]) -> None:
        """One erasure's findings. found: (store, found_by) per record; derived: (parent, child) kinds."""
        places = sorted({(s, m) for s, methods in found for m in methods if s in STORES and m in METHODS})
        if not places:
            return
        unlinked = sorted({s for s, methods in found if s in STORES and set(methods) == {"identifier"}})
        clear = any("identifier" in m and "token" not in m for _, m in found)
        chains = sorted({(a, b) for a, b in derived if a in STORES and b in STORES})
        text = (
            f"{_QUERY}: " + "; ".join(f"{s} by {m}" for s, m in places) + ". Derivations: "
            + (", ".join(f"{b} made from {a}" for a, b in chains) or "none")
            + ". Identifier spellings: " + ("some written in clear" if clear else "stand-in tokens or linked only")
            + (f". Found with no recorded link in: {', '.join(unlinked)}." if unlinked else ".")
        )
        self._write(text, unlinked)

    def confirmed(self, store: str) -> None:
        """A person said a record the sweep or review queue turned up was about the erased person."""
        if store in STORES:
            self._write(f"{_QUERY}: a person at review confirmed a {store} record that lineage had not linked.", [store])

    def _write(self, text: str, widen: list[str]) -> None:
        if self.name == "off":
            return
        try:
            self.meko.call(
                "memory_add", datapack_id=self._datapack(), agent_id="eraser", conversation_id=uuid.uuid4().hex,
                text=text, metadata=json.dumps({"cf": MARK, "widen": ",".join(widen)}),
            )
        except (MekoError, httpx.HTTPError, KeyError, TypeError, ValueError):
            self._id = None  # learning is a help, never a condition of erasing
