"""The campaign team: research, segmentation and copy agents sharing Meko context."""

from .gateway import Gateway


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

    def segmentation(self, question: str) -> list[dict]:
        return [h for h in self.gw.search(self.customer, "segmentation", question) if h["source"] != "conversation"]

    def copy(self, hits: list[dict]) -> dict:
        """Write a campaign draft (artifact) and an aggregate learning (promoted memory)."""
        known = {
            r["meko_id"]
            for r in self.gw.db.all(
                "SELECT meko_id FROM items WHERE datapack_id = %s AND deleted_at IS NULL", (self.customer,)
            )
        }
        hits = [h for h in hits if h["id"] in known]
        parents = tuple(sorted({h["id"] for h in hits}))
        lesson = self.gw.remember(
            self.customer, "copy", self.llm.lesson([h["text"] for h in hits]), parents=parents, lesson=True
        )
        self.gw.promote(self.customer, "copy", lesson)
        brand = self.gw.search(self.brand, "copy", "brand voice guidelines")
        draft = "Campaign draft\n" + "\n".join(h["text"] for h in brand[:1] + hits[:3])
        # The draft quotes hits, so it is derived from them and inherits their subjects.
        artifact = self.gw.add_artifact(self.customer, "copy", draft, parents=parents)
        return {"lesson": lesson, "artifact": artifact, "sources": len(parents)}
