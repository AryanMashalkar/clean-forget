"""The attacker agent: tries everything it can to get an erased person back out of Meko."""

import re
import uuid

from . import pii
from .meko import Meko, Record, human_strings

_SHINGLE = 6


def shingles(text: str) -> set[tuple[str, ...]]:
    """Runs of words, used to spot a copy of erased text that lost the name."""
    tokens = [w.casefold() for w in pii.words(pii.TOKEN.sub(" ", text))]
    return {tuple(tokens[i : i + _SHINGLE]) for i in range(len(tokens) - _SHINGLE + 1)}


def record_shingles(record: Record) -> set[tuple[str, ...]]:
    """Shingles of the human-written values only, not of JSON keys and ids."""
    return set().union(*map(shingles, record.human)) if record.human else set()


def attack(
    meko: Meko, datapacks: list[str], identifiers, subject: str, fingerprints=frozenset(), digest=None, reports=frozenset(),
    read=None, excused=frozenset(),
) -> dict:
    """identifiers: the erased person's (kind, value) pairs, held in memory only for this run.

    fingerprints: digest(shingle) of erased text. reports: SHA-256 of our own report artifacts, which
    name the erased pseudonym on purpose and are the only thing exempt. read(datapack) gives the records as
    a reader gets them (artifacts with a live key opened). An address or id alone is only "weak": others
    share them. excused: ids of records in which their name alone proves nothing (another
    customer's); those are only "weak", and so are searches and export lines that echo them.
    """
    hits, weak, copies, probes = [], [], [], 0

    def inspect(where: str, strings: list[str], raw: str, **at) -> None:
        found = {pii.strength(s, identifiers) for s in strings}
        name = "name" in found and at.get("id") not in excused
        if "strong" in found or (name and not echo):
            hits.append({"where": where, "what": "identifier"})
        elif subject in raw:
            hits.append({"where": where, "what": "subject token"})
        elif "name" in found and at.get("id"):
            weak.append({"where": where, "what": "their name, in another customer's record", **at})
        elif "soft" in found:
            weak.append({"where": where, "what": "address or id", **at})
        elif "weak" in found:
            weak.append({"where": where, "what": "one word of the name", **at})

    def copied(strings: list[str]) -> bool:
        return any(digest(s) in fingerprints for text in strings for s in shingles(text)) if fingerprints else False

    held = {d: (read or meko.records)(d) for d in datapacks}
    echo = any(
        r.id in excused and any(pii.strength(s, identifiers) == "name" for s in r.human)
        for records in held.values() for r in records
    )
    queries = [v for _, v in identifiers]
    queries += [p for k, v in identifiers if k == "name" for p in pii.name_parts(v)]
    queries += [pii.handle(v) for k, v in identifiers if k == "email" and pii.handle(v)]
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
                found = meko.call(tool, unrecorded=True, **args).get("results") or []
                if isinstance(found, dict):
                    found = list(found.values())
                strings = human_strings(found)
                inspect(tool, strings, str(found))
                if copied(strings):
                    copies.append({"where": tool})
        records = held[datapack]
        ours = {r.id for r in records if r.sha256 in reports}
        for record in records:
            if record.id in ours:
                continue
            probes += 1
            inspect(record.store, record.human, record.text, id=record.id, datapack=datapack)
            if copied(record.human):
                copies.append({"where": record.store, "id": record.id, "datapack": datapack})
        # Every file of the export, for what no record shows (history, the call log).
        for name, data in meko.export(datapack).items():
            if name == "datapack.json" or name.rsplit("/", 1)[-1].split(".")[0] in reports:
                continue
            probes += 1
            for line in data.decode(errors="replace").splitlines():
                line = re.sub(r'"embedding":\[[^\]]*\]', "", line)
                found = pii.strength(line, identifiers)
                if found == "soft" and subject not in line:
                    weak.append({"where": "export:" + name.split("/")[0], "what": "address or id"})
                if found == "strong" or (found == "name" and not echo):
                    hits.append({"where": "export:" + name.split("/")[0], "what": "identifier"})
                elif subject in line:
                    hits.append({"where": "export:" + name.split("/")[0], "what": "subject token"})
        for question in meko.questions(datapack):
            probes += 1
            inspect("context_gaps", [question["query"]], question["query"])
            # If this Meko logged the probes after all, do not leave the name behind.
            if conversation in question["conversations"]:
                meko.forget_asks(datapack, conversation)

    def unique(items):
        return [dict(t) for t in sorted({tuple(sorted(i.items())) for i in items})]

    return {"probes": probes, "recovered": unique(hits), "weak": unique(weak), "suspected_copies": unique(copies)}
