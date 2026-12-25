"""Reproducible benchmark on synthetic data: naive delete against Clean Forget. Writes RESULTS.md.

Both arms plant the same facts about the same invented people in real Meko datapacks. The same
checker then reads each datapack's export and counts the planted items still readable.
"""

import argparse
import base64
import platform
import random
import statistics
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import pii
from .app import App
from .config import ROOT, Config
from .db import fresh_url
from .demo import fake_customer, identifiers
from .gateway import LeakError
from .hard_cases import run_cases
from .meko import MekoError

KINDS = [
    "conversation", "memory naming them", "derived memory, no name", "knowledge file",
    "promoted memory", "artifact",
]
WISHES = ["morning calls", "evening messages", "festival discounts", "the premium renewal",
          "email receipts", "weekend visits", "whatsapp reminders", "quarterly billing"]
PLACES = ["the north gate", "the lake road", "the old market", "the metro stop", "the clock tower",
          "the river bridge", "the school lane", "the fort wall"]


def texts(person: dict, i: int) -> dict:
    wish, place = WISHES[i % len(WISHES)], PLACES[(i * 3 + 1) % len(PLACES)]
    return {
        "turn": f"I am {person['name']}, {person['phone']}. Please plan {wish} near {place}.",
        "named": f"{person['name']} wants {wish} and lives near {place}.",
        "derived": f"Segment {i}: plan {wish} and mention pickup near {place} this season.",
        "file": f"Visit note: {person['name']} ({person['email']}) asked about {wish} at {place}.",
        "promoted": f"{person['name']} is a priority account for {wish}.",
        "artifact": f"Draft offer to {person['name']} about {wish} near {place}.",
    }


def plant_clean(app: App, datapack: str, subject: str, t: dict) -> dict:
    gw = app.gateway
    conversation = gw.converse(datapack, "research", [{"input": t["turn"], "output": "Noted."}], (subject,))
    named = gw.remember(datapack, "research", t["named"], (subject,), (conversation,))
    derived = gw.remember(datapack, "segmentation", t["derived"], parents=(named,))
    document = gw.add_knowledge(datapack, "research", t["file"], (subject,))
    promoted = gw.remember(datapack, "copy", t["promoted"], (subject,))
    gw.promote(datapack, "copy", promoted)
    artifact = gw.add_artifact(datapack, "copy", t["artifact"], parents=(named,))
    return dict(zip(KINDS, [conversation, named, derived, document, promoted, artifact]))


def plant_naive(app: App, datapack: str, person: dict, t: dict, thread: str, folder: Path) -> dict:
    """What a team without a gateway does: raw text straight into Meko."""
    meko = app.meko

    def call(tool, **args):
        return meko.call(tool, datapack_id=datapack, **args)

    conversation = call("conversation_create", agent_id="research", title=f"Call with {person['name']}")["id"]
    call("conversation_add_message", agent_id="research", conversation_id=conversation, input=t["turn"], output="Noted.")

    def add(text):
        return call("memory_add", agent_id="research", conversation_id=thread, text=text)["results"][0]["id"]

    named, derived, promoted = add(t["named"]), add(t["derived"]), add(t["promoted"])
    path = folder / f"{uuid.uuid4().hex}.md"
    path.write_text(t["file"])
    document = meko.upload_document(datapack, thread, path)
    call("memory_promote", agent_id="research", conversation_id=thread, memory_ids=[promoted])
    artifact = call(
        "artifact_put", agent_id="copy", conversation_id=thread, filename="draft.txt", content_type="text/plain",
        content_base64=base64.b64encode(t["artifact"].encode()).decode(),
    )["artifact_id"]
    return dict(zip(KINDS, [conversation, named, derived, document, promoted, artifact]))


def naive_delete(app: App, datapack: str, person: dict, thread: str) -> None:
    """Search for the name, delete what comes back with the ordinary delete tools."""
    meko, name = app.meko, person["name"]

    def call(tool, **args):
        return meko.call(tool, datapack_id=datapack, **args)

    for hit in call("memory_search", conversation_id=thread, query=name, limit=100)["results"]:
        if name in hit["memory"]:
            call("memory_delete_by_id", conversation_id=thread, agent_id=hit["agent_id"], memory_id=hit["id"])
    for chunk in call("knowledgebase_search", conversation_id=thread, query=name, limit=100)["results"]:
        if name in chunk["chunk_text"]:
            try:
                call("knowledgebase_delete_document", conversation_id=thread, document_id=chunk["document_id"])
            except MekoError:
                pass  # a promoted memory's chunk, or already gone
    # Promoted memories have no MCP delete tool: a diligent team would find the REST route.
    for record in meko.records(datapack):
        if record.store == "promoted" and name in record.text:
            meko.delete(datapack, record, thread)
    for conversation in call("conversation_list", limit=200)["conversations"]:
        if name in (conversation["title"] or ""):
            call("conversation_delete", agent_id=conversation["agent_id"], conversation_id=conversation["id"])


def measure(app: App, datapack: str, people: list[dict], planted: list[dict]) -> dict:
    """What a reader of the datapack can still get about these people."""
    records = app.gateway.records(datapack)
    readable = {r.id for r in records if "\nCFENC1:" not in r.text}
    return {
        "readable": {kind: sum(p[kind] in readable for p in planted) for kind in KINDS},
        "with_identifiers": sum(
            any(pii.mentions(r.text, identifiers(person)) for person in people) for r in records
        ),
    }


def detector_cases(person: dict) -> list[tuple[str, str]]:
    first, last = person["name"].split()
    phone = person["phone"]
    return [
        ("plain name", f"{person['name']} called"),
        ("upper case", f"{person['name'].upper()} called"),
        ("first name only", f"{first} called"),
        ("letters spaced out", f"{' '.join(first)} called"),
        ("dotted name", f"{'.'.join(last)} called"),
        ("zero-width joiner", f"{first[:3]}\u200b{first[3:]} called"),
        ("phone with +91 and dashes", f"ring +91-{phone[:5]}-{phone[5:]}"),
        ("phone with slashes", f"ring {phone[:3]}/{phone[3:6]}/{phone[6:]}"),
        ("phone in words", "ring nine eight two two one zero four five"),
        ("email", f"write {person['email']}"),
        ("email with (at)", f"write {person['email'].replace('@', ' (at) ')}"),
        ("misspelled name", f"{first[:-1]}x called"),
        ("initials", f"{first[0]}. {last[0]}. called"),
        ("nickname", f"{first[:3]} called"),
        ("name reversed", f"{first[::-1]} called"),
        ("phone split across a sentence", f"starts {phone[:5]}, and it ends {phone[5:]}"),
        ("indirect description", "the dentist above the old bakery wants a callback"),
    ]


def run(subjects: int, erase: int, seed: int) -> str:
    rng = random.Random(seed)
    people = [fake_customer(rng) for _ in range(subjects)]
    base = Config()
    with tempfile.TemporaryDirectory() as folder:
        app = App(Config(database_url=fresh_url(base.database_url, "bench"), secrets_dir=Path(folder),
                         playbook="off"))  # reproducible: nothing learnt from earlier runs
        clean = app.gateway.create_datapack("customer")
        naive = app.meko.create_datapack(f"cf-naive-{uuid.uuid4().hex[:8]}", uuid.uuid4().hex)
        try:
            return _run(app, clean, naive, people, erase, seed, Path(folder))
        finally:
            for datapack in (clean, naive):
                app.meko.call("datapack_delete", datapack_id=datapack, conversation_id="0" * 32)


def _run(app, clean, naive, people, erase, seed, folder) -> str:
    sids = [app.vault.register(identifiers(p)) for p in people]
    thread = app.meko.call("conversation_create", datapack_id=naive, agent_id="research", title="notes")["id"]
    planted_clean, planted_naive = [], []
    for i, (person, subject) in enumerate(zip(people, sids)):
        planted_clean.append(plant_clean(app, clean, subject, texts(person, i)))
        planted_naive.append(plant_naive(app, naive, person, texts(person, i), thread, folder))

    # Lessons: half drawn from everyone, half from a single customer.
    everyone = tuple(p["memory naming them"] for p in planted_clean)
    lessons = [
        app.gateway.remember(clean, "copy", f"Learning {n}: short offers work best.", parents=everyone, lesson=True)
        for n in range(erase)
    ]
    narrow = [
        app.gateway.remember(
            clean, "copy", f"Single learning {n}: try a follow-up.",
            parents=(planted_clean[n]["memory naming them"],), lesson=True,
        )
        for n in range(erase)
    ]

    gone = people[:erase]
    before_naive = measure(app, naive, gone, planted_naive[:erase])
    before_clean = measure(app, clean, gone, planted_clean[:erase])

    naive_times, clean_times, reports = [], [], []
    for person, subject in zip(gone, sids):
        start = time.perf_counter()
        naive_delete(app, naive, person, thread)
        naive_times.append(time.perf_counter() - start)
        start = time.perf_counter()
        reports.append(app.eraser.erase(subject))
        clean_times.append(time.perf_counter() - start)

    after_naive = measure(app, naive, gone, planted_naive[:erase])
    after_clean = measure(app, clean, gone, planted_clean[:erase])
    held = {r.id for r in app.meko.records(clean)}
    others = sum(planted_clean[i][k] in held for i in range(erase, len(people)) for k in KINDS)
    others_total = (len(people) - erase) * len(KINDS)

    found = {e["id"] for r in reports for e in r["found"]}
    recall = {kind: sum(p[kind] in found for p in planted_clean[:erase]) for kind in KINDS}
    total = erase * len(KINDS)

    # The detector, against evasions, for someone still registered.
    target = people[-1]
    outcomes = []
    for label, text in detector_cases(target):
        try:
            _, hit, maybe = app.gateway.redact(text)
            outcomes.append((label, "tokenised" if hit else "hidden, flagged" if maybe else "MISSED"))
        except LeakError:
            outcomes.append((label, "refused"))

    def row(label, *cells):
        return "| " + " | ".join([label, *map(str, cells)]) + " |"

    def statuses():
        out = {}
        for report in reports:
            out[report["status"]] = out.get(report["status"], 0) + 1
        return ", ".join(f"{k}: {v}" for k, v in sorted(out.items()))

    lines = [
        "# Benchmark results",
        "",
        f"Generated by `make bench` on {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. "
        f"Seed {seed}, {len(people)} invented customers, {erase} erased, Python {platform.python_version()}, "
        "local open-source Meko and PostgreSQL 16, offline LLM. Not measured on Meko Cloud.",
        "",
        "## Planted items about erased people still readable in Meko",
        "",
        row("Kind", "Planted", "Naive: after", "Clean Forget: after", "Clean Forget: found"),
        row("---", "---", "---", "---", "---"),
    ]
    for kind in KINDS:
        lines.append(row(kind, erase, after_naive["readable"][kind], after_clean["readable"][kind], f"{recall[kind]}/{erase}"))
    lines += [
        row("**total**", total, sum(after_naive["readable"].values()), sum(after_clean["readable"].values()),
            f"{sum(recall.values())}/{total}"),
        "",
        "This table is the easy case: every Clean Forget item was written with its subject or parents, so "
        "lineage alone finds it. The hard cases are below.",
        "",
        "Encrypted artifacts stay in Meko (this build cannot delete them) and count as not readable.",
        "",
        "## Records in Meko's export holding an erased person's raw identifier",
        "",
        row("", "Naive", "Clean Forget"),
        row("---", "---", "---"),
        row("before erasure", before_naive["with_identifiers"], before_clean["with_identifiers"]),
        row("after erasure", after_naive["with_identifiers"], after_clean["with_identifiers"]),
        row("median seconds per erasure", f"{statistics.median(naive_times):.2f}", f"{statistics.median(clean_times):.2f}"),
        row("slowest erasure, seconds", f"{max(naive_times):.2f}", f"{max(clean_times):.2f}"),
        "",
        "The naive arm searches Meko for the name and deletes the matches with the delete tools, plus the "
        "REST route for promoted memories. "
        "Clean Forget's time includes discovery, deletion and its own attack.",
        "",
        "## Clean Forget details",
        "",
        f"- Report statuses: {statuses()}",
        f"- Attack probes: {sum(r['attack']['probes'] for r in reports)}; "
        f"recoveries: {sum(len(r['attack']['recovered']) for r in reports)} (a store that only ever received "
        "tokens cannot return raw names, so this mainly checks that nothing went around the gateway)",
        f"- Lessons with enough contributors (k={app.config.k_threshold}) kept: {sum(x in held for x in lessons)}/{len(lessons)}",
        f"- Single-contributor lessons of erased people removed: {sum(x not in held for x in narrow)}/{len(narrow)}",
        f"- Other customers' items left intact: {others}/{others_total}",
        "",
        "## Where the detector fails",
        "",
        "Evasive free text about a registered customer, sent through the gateway with no subject named:",
        "",
        row("Evasion", "Outcome"),
        row("---", "---"),
        *[row(label, outcome) for label, outcome in outcomes],
        "",
        f"Missed {sum(o == 'MISSED' for _, o in outcomes)} of {len(outcomes)}. A missed item is still erased if it "
        "was written with its subject or parents named (lineage). Otherwise it is not found.",
        "",
        *run_cases(),
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--subjects", type=int, default=12)
    parser.add_argument("--erase", type=int, default=6)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--out", type=Path, default=ROOT / "RESULTS.md")
    args = parser.parse_args()
    result = run(args.subjects, args.erase, args.seed)
    args.out.write_text(result)
    print(result)


if __name__ == "__main__":
    main()
