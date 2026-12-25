"""The campaign team: research, segmentation and copy agents sharing Meko context."""

import httpx

from .gateway import _LETTERS, Gateway, LeakError
from .llm import OfflineLLM


class Team:
    def __init__(self, gateway: Gateway, llm, customer: str, brand: str):
        self.gw, self.llm, self.customer, self.brand = gateway, llm, customer, brand

    def research(self, subject: str, note: str) -> dict:
        """Store what was learned about one customer, with the conversation it came from."""
        conversation = self.gw.converse(
            self.customer, "research",
            [{"input": note, "output": "Noted for the campaign.",
              "reasoning": "A stated preference shapes future outreach.",
              "plan": ["Read the call note.", "Save the preference."]}],
            subjects=(subject,), title="customer call",
        )
        memory = self.gw.remember(self.customer, "research", note, subjects=(subject,), parents=(conversation,))
        return {"conversation": conversation, "memory": memory}

    def segmentation(self, question: str) -> str:
        """Pick what the campaign should use, and leave the choice as a decision trace for the others."""
        hits = [h for h in self.gw.search(self.customer, "segmentation", question) if h["source"] == "memory"]
        known = self._known()
        found = {h["id"]: h["text"] for h in hits if h["id"] in known}
        # The model is shown the question as it was redacted on the way into Meko, never as typed.
        asked = self.gw.redact(question)[0]
        try:
            picked = self.llm.select(asked, list(found.values())) if found else []
        except httpx.HTTPError:
            picked = range(len(found))
        ids = [list(found)[i] for i in picked]
        return self.gw.converse(
            self.customer, "segmentation",
            [{"input": question, "output": "Selected.", "reasoning": f"Chosen by {self.llm.name}.",
              "plan": [f"use {_code(i)}" for i in ids]}],
            parents=tuple(ids), title="segment trace",
        )

    def copy(self, trace: str) -> dict:
        """Read the segmentation agent's trace, then write a learning (promoted) and a draft (artifact)."""
        turns = self.gw.trace(self.customer, "copy", trace)
        codes = {_code(i): i for i in self._known()}
        parents = tuple(sorted(
            {codes[c] for t in turns for c in (line.removeprefix("use ") for line in t["plan"] or []) if c in codes}
        ))
        notes = [self.gw.memory(self.customer, "copy", i) for i in parents]
        try:
            lesson = self.gw.remember(self.customer, "copy", self.llm.lesson(notes), parents=parents, lesson=True)
        except (LeakError, httpx.HTTPError):
            lesson = self.gw.remember(
                self.customer, "copy", OfflineLLM().lesson(notes), parents=parents, lesson=True
            )
        self.gw.promote(self.customer, "copy", lesson)
        # Earlier learnings go into a draft only once a person has kept them (the new one still waits).
        approved = [
            r["meko_id"] for r in self.gw.db.all(
                "SELECT meko_id FROM items WHERE datapack_id = %s AND approved AND deleted_at IS NULL "
                "ORDER BY meko_id LIMIT 3", (self.customer,)
            )
        ]
        kept = [self.gw.memory(self.customer, "copy", i) for i in approved]
        brand = self.gw.search(self.brand, "copy", "brand voice guidelines")
        voice = [h["text"] for h in brand[:1]]
        sources = parents + tuple(approved)
        # The draft is written from the notes, so it is derived from them and inherits their subjects.
        try:
            artifact = self.gw.add_artifact(
                self.customer, "copy", self.llm.draft(voice, kept + notes[:3]), parents=sources
            )
        except (LeakError, httpx.HTTPError):  # a model that fails or leaks: fall back to plain assembly
            artifact = self.gw.add_artifact(
                self.customer, "copy", OfflineLLM().draft(voice, kept + notes[:3]), parents=sources
            )
        return {"lesson": lesson, "artifact": artifact, "sources": len(parents), "trace": trace}

    def _known(self) -> set[str]:
        rows = self.gw.db.all(
            "SELECT meko_id FROM items WHERE datapack_id = %s AND deleted_at IS NULL "
            "AND kind IN ('memory', 'promoted')", (self.customer,)
        )
        return {r["meko_id"] for r in rows}


def _code(item: str) -> str:
    """An item id as one word of letters: digits in a plan would look like a phone number."""
    return item.replace("-", "").translate(_LETTERS)
