"""Why a stored item is the way it is: who wrote it, who was handed it, what it was made from, the
decision trace Meko holds, and why an erasure deleted or kept it. Reads only, and records no read.

Meko supplies the trace (a conversation's turns with their reasoning, plan and produced memories) and
its call log (which memory searches returned the item); PostgreSQL supplies lineage, gateway reads and
reports. Text is returned as Meko stores it, so names stay stand-in tokens.
"""

import json

from .meko import MekoError, MekoGone


def _item(row) -> dict:
    return {"id": row["meko_id"], "store": row["kind"], "agent": row["agent_id"], "deleted": bool(row["deleted_at"])}


def why(app, item_id: str) -> dict | None:
    """None when the gateway never wrote such an item."""
    db, meko = app.db, app.meko
    row = db.one("SELECT * FROM items WHERE meko_id = %s", (item_id,))
    if not row:
        return None
    datapack = row["datapack_id"]
    parents = db.all(
        "SELECT DISTINCT i.* FROM item_parents p JOIN items i ON i.meko_id = p.parent_id "
        "WHERE p.datapack_id = %s AND p.meko_id = %s", (datapack, item_id)
    )
    children = db.all(
        "SELECT DISTINCT i.* FROM item_parents p JOIN items i ON i.meko_id = p.meko_id AND i.datapack_id = p.datapack_id "
        "WHERE p.parent_id = %s", (item_id,)
    )

    readers = [
        {"agent": r["agent_id"], "via": "gateway", "at": r["at"].isoformat(timespec="seconds")}
        for r in db.all("SELECT * FROM reads WHERE datapack_id = %s AND meko_id = %s ORDER BY at", (datapack, item_id))
    ]
    trace, unavailable = [], []
    try:
        for call in meko.calls(datapack):
            if any(item_id in (step.get("ids") or []) for step in call.get("steps") or []):
                readers.append({"agent": call["agent_id"], "via": "meko call log: " + call["tool"], "at": call["at"]})
        # The item's own turns if it is a conversation, those of the conversations it was made from, and
        # those made from it or from the same records (the segmentation agent's choice of notes).
        chosen = db.all(
            "SELECT DISTINCT i.* FROM item_parents p JOIN items i ON i.meko_id = p.meko_id AND i.datapack_id = p.datapack_id "
            "WHERE i.kind = 'conversation' AND p.parent_id = ANY(%s)", ([item_id, *(p["meko_id"] for p in parents)],)
        )
        for talk in {t["meko_id"]: t for t in [row, *parents, *chosen]}.values():
            if talk["kind"] != "conversation":
                continue
            reply = meko.rest("GET", f"/datapacks/{talk['datapack_id']}/conversations/{talk['meko_id']}", missing_ok=True)
            if reply.status_code == 404:
                unavailable.append(f"conversation {talk['meko_id']} was deleted, and its trace with it")
                continue
            for turn in reply.json()["data"]["conversation"]["thread"]:
                trace.append({
                    "conversation": talk["meko_id"], "agent": talk["agent_id"], "asked": turn.get("input", ""),
                    "answered": turn.get("output", ""), "reasoning": turn.get("reasoning", ""),
                    "plan": turn.get("plan") or [], "memory_ids": turn.get("memory_ids") or [],
                })
    except (MekoGone, MekoError):
        unavailable.append("Meko could not be read for the trace or the call log")

    decisions = {}  # per erased subject, the latest report's word on this item
    for report in db.all("SELECT subject_id, body FROM reports ORDER BY seq"):
        body = json.loads(report["body"])
        said = []
        for entry in body["found"]:
            if entry["id"] == item_id:
                said.append(f"{entry['action']}: found by {' and '.join(entry['found_by'])}")
        for lesson in body["lessons"]:
            if lesson["id"] == item_id:
                said.append(
                    f"as a lesson it was {lesson['action']}: {lesson['other_contributors']} other contributors, "
                    f"{lesson['k']} needed"
                )
        said += [f"sent to a person: {e['why']}" for e in body["needs_review"] if e.get("id") == item_id]
        said += [f"a person chose to {r['decision']} it" for r in body.get("reviews", []) if r["id"] == item_id]
        if said:
            decisions[report["subject_id"]] = said
    return {
        **_item(row), "approved": row["approved"],
        "made_from": [_item(p) for p in parents], "used_to_make": [_item(c) for c in children],
        "read_by": readers, "trace": trace, "unavailable": unavailable,
        "erasure": [{"subject": s, "because": said} for s, said in decisions.items()],
    }
