"""Cases where lineage and tokens give no help: nobody names a subject or parent when writing.

Written by the author of the detector, after it, partly from an independent review's findings. So
they are not an independent held-out set. The detector was not changed after their first run.
"""

import tempfile
from pathlib import Path

from .app import App
from .config import Config
from .db import fresh_url
from .gateway import LeakError

ANJALI = [("name", "Anjali Deshpande"), ("phone", "9823012345"), ("email", "anjali.d@example.com")]
PRIYANKA = [("name", "प्रियंका चतुर्वेदी")]
KAVITHA = [("name", "கவிதா ராமன்")]
NOTE = "Wants the blue ledger delivered behind the old temple after sunset."

# (label, person, how it is written: "gateway", "raw" (around it) or "half" (the write fails), text)
ABOUT_THEM = [
    ("full name", ANJALI, "gateway", "Anjali Deshpande is allergic to peanuts."),
    ("name written surname first", ANJALI, "gateway", "Deshpande, Anjali: allergic to peanuts."),
    ("name run together as a hashtag", ANJALI, "gateway", "Loved by #AnjaliDeshpande this week."),
    ("phone, spaced differently", ANJALI, "gateway", "Call +91 98 2301 2345 about the allergy."),
    ("email", ANJALI, "gateway", "anjali.d@example.com reported an allergy."),
    ("first name only", ANJALI, "gateway", "Anjali is allergic to peanuts."),
    ("surname with a title", ANJALI, "gateway", "Deshpande madam is allergic to peanuts."),
    ("nickname", ANJALI, "gateway", "Anju is allergic to peanuts."),
    ("misspelt name", ANJALI, "gateway", "Anjli is allergic to peanuts."),
    ("initials", ANJALI, "gateway", "A.D. is allergic to peanuts."),
    ("user handle", ANJALI, "gateway", "anj_desh92 posted about a peanut allergy."),
    ("pronoun only", ANJALI, "gateway", "She is allergic to peanuts."),
    ("indirect description", ANJALI, "gateway", "The cardiologist in flat 4B is allergic to peanuts."),
    ("Latin name written in Devanagari", ANJALI, "gateway", "अंजलि को मूंगफली से एलर्जी है"),
    ("Hindi first name", PRIYANKA, "gateway", "प्रियंका को मधुमेह है"),
    ("Hindi name with a case suffix", PRIYANKA, "gateway", "प्रियंकाला मधुमेह आहे"),
    ("Hindi name written in Latin", PRIYANKA, "gateway", "Priyanka has diabetes."),
    ("Tamil first name", KAVITHA, "gateway", "கவிதா காலையில் அழைக்க விரும்புகிறார்"),
    ("exact copy of their note, name gone", ANJALI, "gateway", NOTE),
    ("reworded copy of their note", ANJALI, "gateway", "Leave the blue account book at the temple's back once dark."),
    ("full name, around the gateway", ANJALI, "raw", "Anjali Deshpande is allergic to peanuts."),
    ("pronoun only, around the gateway", ANJALI, "raw", "She is allergic to peanuts."),
    ("write that failed after Meko took it", ANJALI, "half", "Takes dialysis on Fridays."),
]
# (label, person to erase, someone else's text that must survive)
NOT_ABOUT_THEM = [
    ("first name is an ordinary word", [("name", "Rose Dmello")], "Customers like rose scented gift boxes."),
    ("another customer, same first name", ANJALI, "Anjali from the Pune store prefers tea."),
    ("name is a word in Meko's own fields", [("name", "Sam Learning")], "Weekend offers convert."),
    ("unrelated note", ANJALI, "Short subject lines work well."),
]


def _case(folder: Path, identifiers, how: str, text: str, declared: bool) -> tuple[str, str]:
    """Write one item, erase the person, say what became of the item and what the report claimed."""
    app = App(Config(database_url=fresh_url(Config().database_url, "hard"), secrets_dir=folder))
    datapack = app.gateway.create_datapack("customer")
    try:
        sid = app.vault.register(identifiers)
        app.gateway.remember(datapack, "research", NOTE, (sid,))  # one properly tagged note of theirs
        item = None
        try:
            if how == "gateway":
                item = app.gateway.remember(datapack, "copy", text, about_no_one=declared)
            elif how == "raw":
                item = app.meko.call(
                    "memory_add", datapack_id=datapack, agent_id="rogue",
                    conversation_id=app.gateway.thread(datapack, "research"), text=text,
                )["results"][0]["id"]
            else:
                real = app.meko.upload_document

                def fails(*args, **kwargs):
                    nonlocal item
                    item = real(*args, **kwargs)
                    raise RuntimeError("indexing timed out")

                app.meko.upload_document = fails
                try:
                    app.gateway.add_knowledge(datapack, "research", text, (sid,))
                except RuntimeError:
                    pass
                app.meko.upload_document = real
        except LeakError:
            return "refused at write", "-"
        report = app.eraser.erase(sid)
        listed = {r["id"] for r in report["needs_review"] + report["attack"]["suspected_copies"] if "id" in r}
        listed |= {n.get("id") for n in report["not_deletable"] if not n["harmless"]}
        if item not in {r.id for r in app.meko.records(datapack)}:
            outcome = "removed"
        elif item in listed:
            outcome = "kept, listed for review"
        elif report["status"] != "complete":
            outcome = "kept, report not complete"
        else:
            outcome = "MISSED"
        return outcome, report["status"]
    finally:
        app.meko.call("datapack_delete", datapack_id=datapack, conversation_id="0" * 32)


def run_cases() -> list[str]:
    """The Markdown section for RESULTS.md."""

    def run(identifiers, how, text, declared=False):
        with tempfile.TemporaryDirectory() as folder:
            return _case(Path(folder), identifiers, how, text, declared)

    about = [
        (label, *run(who, how, text), *(run(who, how, text, True) if how == "gateway" else ("same", "same")))
        for label, who, how, text in ABOUT_THEM
    ]
    others = [(label, *run(who, "gateway", text, True)) for label, who, text in NOT_ABOUT_THEM]
    count = lambda rows, outcome, col=1: sum(r[col].startswith(outcome) for r in rows)  # noqa: E731

    def tally(col):
        rows = [r if r[col] != "same" else (*r[:3], r[1], r[2]) for r in about]
        return (
            f"{count(rows, 'removed', col)} removed, {count(rows, 'kept', col)} kept but not passed off as "
            f"complete, {count(rows, 'refused', col)} refused at write, **{count(rows, 'MISSED', col)} missed**"
        )

    return [
        "## Hard cases: no subject or parent given",
        "",
        "Each case: one person, one extra item written without naming a subject or parent, then erasure. "
        "Two writers: one says nothing (the item is listed as undeclared, so the report cannot say "
        "`complete`), one wrongly declares it `about_no_one` (which the report believes, leaving only the "
        "detector and the semantic sweep). `MISSED` means still readable and the report said `complete`. "
        "Written by the detector's author (some from an independent review), so not an independent test set.",
        "",
        "| About the erased person | Says nothing | Report | Declares about no one | Report |",
        "| --- | --- | --- | --- | --- |",
        *["| " + " | ".join(row) + " |" for row in about],
        "",
        f"Of {len(about)}, writer says nothing: {tally(1)}.",
        "",
        f"Of {len(about)}, writer wrongly declares about no one: {tally(3)}.",
        "",
        "| Not about them (declared about no one; should survive) | What happened to it | Report |",
        "| --- | --- | --- |",
        *[f"| {a} | {b.replace('MISSED', 'survived')} | {c} |" for a, b, c in others],
        "",
        f"Other people's items deleted: {count(others, 'removed')} of {len(others)}.",
        "",
    ]
