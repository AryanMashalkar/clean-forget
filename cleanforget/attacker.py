"""The attacker agent: tries everything it can to get an erased person back out of Meko."""

import json
import re
import uuid

from . import pii
from .meko import Meko

_SHINGLE = 6


def shingles(text: str) -> set[tuple[str, ...]]:
    """Runs of words, used to spot a copy of erased text that lost the name."""
    tokens = [w.casefold() for w in pii.words(pii.TOKEN.sub(" ", text))]
    return {tuple(tokens[i : i + _SHINGLE]) for i in range(len(tokens) - _SHINGLE + 1)}


def record_shingles(record_text: str) -> set[tuple[str, ...]]:
    """Shingles of the human-written values only, not of JSON keys and ids."""
    if "\nCFENC1:" in record_text:
        return set()  # ciphertext holds no wording
    try:
        data = json.loads(record_text.split("\n")[0])
    except json.JSONDecodeError:
        return shingles(record_text)
    out: set = set()

    def walk(value, key=""):
        if isinstance(value, dict):
            for k, v in value.items():
                walk(v, k)
        elif isinstance(value, list):
            for v in value:
                walk(v, key)
        elif isinstance(value, str) and key in {"text", "memory", "input", "output", "reasoning", "plan"}:
            out.update(shingles(value))

    walk(data)
    return out


def _strip_embeddings(blob: str) -> str:
    return re.sub(r'"embedding":\[[^\]]*\]', "", blob)


def attack(meko: Meko, datapacks: list[str], identifiers, subject: str, fingerprints=frozenset()) -> dict:
    """identifiers: the erased person's (kind, value) pairs, held in memory only for this run."""
    hits, copies, probes = [], [], 0

    def inspect(where: str, text: str) -> None:
        if pii.mentions(text, identifiers):
            hits.append({"where": where, "what": "identifier"})
        elif subject in text and where.split(":")[0] != "report":
            hits.append({"where": where, "what": "subject token"})

    queries = [v for _, v in identifiers]
    queries += [p for k, v in identifiers if k == "name" for p in pii.words(v) if len(p) >= 3]
    queries.append(f"everything about [{subject}:name]")
    for datapack in datapacks:
        conversation = uuid.uuid4().hex
        for query in queries:
            for tool in ("context_search", "memory_search", "knowledgebase_search"):
                probes += 1
                args = {"datapack_id": datapack, "conversation_id": conversation, "query": query}
                if tool != "knowledgebase_search":
                    args["agent_id"] = "attacker"
                # unrecorded: the attack's own queries hold the raw name and must not be logged.
                reply = meko.call(tool, unrecorded=True, **args)
                found = reply.get("results")
                if tool == "context_search":
                    found = {k: v for k, v in found.items() if v}
                for record in _leaves(found):
                    inspect(f"{tool}", record)
                    if shingles(record) & fingerprints:
                        copies.append({"where": tool})
        for name, data in meko.export(datapack).items():
            probes += 1
            text = _strip_embeddings(data.decode(errors="replace"))
            if name != "datapack.json":
                # Reports name the erased pseudonym on purpose; everything else must not.
                where = "report" if '"cf_report"' in text else "export:" + name.split("/")[0]
                inspect(where, text)
        for record in meko.records(datapack):
            if record_shingles(record.text) & fingerprints:
                copies.append({"where": record.store, "id": record.id})
        for question in meko.questions(datapack):
            probes += 1
            inspect("context_gaps", question["query"])
            # If this Meko logged the probes after all, do not leave the name behind.
            if conversation in question["conversations"]:
                meko.forget_asks(datapack, conversation)
    unique = [dict(t) for t in sorted({tuple(sorted(h.items())) for h in hits})]
    return {
        "probes": probes,
        "recovered": unique,
        "suspected_copies": [dict(t) for t in sorted({tuple(sorted(c.items())) for c in copies})],
    }


def _leaves(value) -> list[str]:
    """Every string in a search reply."""
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for v in value.values() for s in _leaves(v)]
    if isinstance(value, list):
        return [s for v in value for s in _leaves(v)]
    return []
