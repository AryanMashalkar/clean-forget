"""End-to-end demo on synthetic customers: campaign, erasure request, attack, report."""

import json
import random
import secrets

from .app import App
from .config import Config
from .db import fresh_url

BRAND = "Brand voice: warm, short sentences, never pushy. Festival offers go out in the morning."


def fake_customer(rng: random.Random) -> dict:
    # 160,000 possible words: invented names must not collide with ones an earlier run left on disk.
    syllables = ["va", "ri", "ko", "ma", "ne", "shu", "ta", "li", "dra", "pe",
                 "zo", "qui", "bha", "lu", "fen", "gor", "hi", "ju", "xa", "wo"]
    word = lambda: "".join(rng.choice(syllables) for _ in range(4)).capitalize()  # noqa: E731
    first, last = word(), word()
    return {
        "name": f"{first} {last}",
        "phone": f"9{rng.randrange(10**8, 10**9)}",
        "email": f"{first}.{last}{rng.randrange(100)}@example.com".lower(),
    }


def identifiers(person: dict) -> list[tuple[str, str]]:
    return [(k, person[k]) for k in ("name", "phone", "email")]


def main() -> None:
    app = App(Config(database_url=fresh_url(Config().database_url, "demo")))
    customer, brand = app.gateway.create_datapack("customer"), app.gateway.create_datapack("brand")
    team = app.team(customer, brand)
    app.gateway.add_knowledge(brand, "research", BRAND, about_no_one=True)
    rng = random.Random(secrets.randbits(64))
    people = [fake_customer(rng) for _ in range(4)]
    subjects = [app.vault.register(identifiers(p)) for p in people]
    wishes = ["a morning call", "a whatsapp discount", "the premium renewal", "a festival email"]
    for person, subject, wish in zip(people, subjects, wishes):
        team.research(subject, f"{person['name']} (phone {person['phone']}) asked for {wish} in the mornings.")
    target, sid = people[0], subjects[0]
    print(f"Target customer (synthetic): {target['name']}, {target['phone']}")
    app.gateway.add_knowledge(customer, "research", f"Field visit: {target['name']} shops on weekends.", (sid,))
    campaign = team.copy(team.segmentation("who prefers mornings, discounts or renewal?"))
    print(f"Campaign built from {campaign['sources']} shared items.")
    print("Draft readable before erasure:", "Campaign draft" in app.gateway.read_artifact(customer, "copy", campaign["artifact"]))
    stored = [r.text for r in app.meko.records(customer)]
    print("Raw name stored anywhere in Meko:", any(target["name"] in t for t in stored))

    print("\nCustomer asks to be erased...")
    report = app.eraser.erase(sid)
    for item in report["found"]:
        print(f"  {item['store']:<12} {item['id'][:8]}  {item['action']:<22} found by {'+'.join(item['found_by'])}")
    for lesson in report["lessons"]:
        print(f"  lesson {lesson['id'][:8]}: {lesson['action']} ({lesson['other_contributors']} other contributors, k={lesson['k']})")
    attack = report["attack"]
    for seen in sorted({(e["agent"], e["item"][:8], e["store"]) for e in report["exposure"]}):
        print("  seen by {:<13} {} {}".format(*seen))
    print(f"Attack: {attack['probes']} probes, {len(attack['recovered'])} recoveries, {len(attack['suspected_copies'])} suspected copies")
    for item in report["needs_review"]:
        print(f"  review {item['id'][:8]} ({item['store']}): {item['why']}")
    print(f"Status: {report['status']} in {report['duration_seconds']}s. Report hash {report['hash'][:16]}...")
    lessons = {r["meko_id"] for r in app.db.all("SELECT meko_id FROM items WHERE is_lesson")}
    if report["needs_review"]:
        print("\nReviewer step (a person's job, scripted here; POST /erasures/{subject}/review):")
    for item in report["needs_review"]:
        if item["id"] not in lessons:
            print(f"  {item['id'][:8]} is left for a person")
            continue
        # Read from the export: Meko has no get-by-id for a promoted memory.
        text = next(json.loads(r.text)["text"] for r in app.gateway.records(item["datapack"]) if r.id == item["id"])
        print(f'  {item["id"][:8]} reads: "{text}"\n  decision: keep, a campaign generality about no one person')
        report = app.eraser.resolve(sid, item["id"], "keep")
        print(f"Status after review: {report['status']}. New report hash {report['hash'][:16]}...")
    print("Reveal of their token now:", app.gateway.reveal(f"Call [{sid}:name]"))
    print("Hash chain:", app.eraser.verify_chain()["valid"])


if __name__ == "__main__":
    main()
