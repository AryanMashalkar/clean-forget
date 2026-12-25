"""One identifier inside, or merely like, another must not be taken for it."""

import pytest

from cleanforget import pii
from cleanforget.demo import identifiers

# (kind, the erased person's value, text holding someone else's)
NEAR_MISSES = [
    ("email", "raj@example.com", "Send it to dhiraj@example.com"),
    ("email", "raj@example.com", "Newsletter has suraj@example.com"),
    ("email", "raj@example.com", "Mail su.raj@example.com"),
    ("email", "raj@example.com", "Mail su-raj@example.com"),
    ("email", "raj@example.com", "Mail o'raj@example.com"),
    ("email", "raj@example.com", "Mail a+raj@example.com"),
    ("email", "raj@example.com", "Mail raj@example.com.au"),
    ("email", "raj@example.com", "Mail raj@example.co"),
    ("email", "raj@example.com", "Mail raj@example.community"),
    ("email", "a.bose@example.com", "Mail abose@example.com"),
    ("email", "ravi.kumar@example.com", "Mail ravi.kumar@other.com"),
    ("email", "ravi.kumar@example.com", "Ask ravi.kumari about it"),
    ("email", "ravi.kumar@example.com", "Ask dr.ravi.kumar about it"),
    ("phone", "9823012345", "Order 198230123450"),
    ("phone", "9823012345", "Ref 9823012345-77"),
    ("phone", "9823012345", "Ref 44-9823012345"),
    ("phone", "9823012345", "London +44 9823012345"),
    ("phone", "9823012345", "Call 9823012346"),
    ("phone", "+44 7911 123456", "Call +91 79111 23456"),
    ("id", "AB123456", "Policy AB1234567"),
    ("id", "AB123456", "Policy XAB123456"),
    ("id", "AB123456", "Policy AB123456-7"),
    ("id", "AB123456", "Policy 9/AB123456"),
    ("address", "14 Lake View Road", "Visit 114 Lake View Road"),
    ("address", "14 Lake View Road", "Visit 2/14 Lake View Road"),
    ("address", "14 Lake View Road", "Visit 14 Lake View Roadside"),
    ("name", "Ravi Kumar", "Ravi Kumar Sharma renewed"),
    ("name", "Ravi Kumar", "Anil Ravi Kumar renewed"),
    ("name", "Ravi Kumar", "Ravi Kumar-Iyer renewed"),
    ("name", "Ravi Kumar", "Mail ravi.kumar@other.com"),
    ("name", "Ravi Kumar", "Ravi Kumaran renewed"),
    ("name", "Ann Marie", "Annmarie prefers evening calls"),
    ("name", "Ann Marie", "Joann Marie prefers evening calls"),
    ("name", "Annmarie Cole", "Ann Marie Cole prefers evening calls"),
]


@pytest.mark.parametrize(("kind", "value", "text"), NEAR_MISSES)
def test_near_miss_is_not_that_identifier(kind, value, text):
    # "soft" addresses and ids never delete on their own; a near miss must not even be that.
    assert pii.strength(text, [(kind, value)]) in (None, "weak")


@pytest.mark.parametrize(
    ("kind", "value", "text", "level"),
    [
        ("email", "raj@example.com", "Mail raj@example.com.", "strong"),
        ("email", "raj@example.com", "<RAJ@Example.com>", "strong"),
        ("phone", "9823012345", "on +91-98230-12345, today", "strong"),
        ("phone", "+91 98230 12345", "on 09823012345", "strong"),
        ("phone", "+44 7911 123456", "on +44 7911-123456", "strong"),
        ("id", "AB123456", "policy ab-123456.", "soft"),
        ("address", "14 Lake View Road", "at 14, Lake View Rd.", "soft"),
        ("name", "Ravi Kumar", "Yesterday Ravi Kumar rang", "name"),
        ("name", "Ravi Kumar", "Call Ravi Kumar on Friday", "name"),
    ],
)
def test_the_identifier_itself_is_still_found(kind, value, text, level):
    assert pii.strength(text, [(kind, value)]) == level


def raw(app, dp, text):
    """A memory written around the gateway, so lineage knows nothing of it."""
    return app.meko.call(
        "memory_add", datapack_id=dp, agent_id="rogue", conversation_id=app.gateway.thread(dp, "research"), text=text
    )["results"][0]["id"]


def left(app, dp):
    return {r.id for r in app.meko.records(dp)}


@pytest.mark.parametrize(
    ("mine", "theirs", "note"),
    [
        ([("name", "Raj Malhotra"), ("email", "raj@example.com")], "Dhiraj Bansal",
         "Send the quote to dhiraj@example.com on Friday"),
        ([("name", "Ravi Kumar")], "Meera Iyer", "Ravi Kumar Sharma wants the yearly plan"),
        ([("name", "Ann Marie")], "Meera Iyer", "Annmarie prefers evening calls"),
        ([("name", "Ravi Kumar")], "Meera Iyer", "Meera heard of the offer from Ravi Kumar"),
    ],
)
@pytest.mark.parametrize("declared", ["another customer", "no one"])
def test_erasure_leaves_another_persons_record(app, mine, theirs, note, declared):
    dp = app.datapack("customer")
    a, b = app.vault.register(mine), app.vault.register([("name", theirs)])
    how = {"subjects": (b,)} if declared == "another customer" else {"about_no_one": True}
    try:
        item = app.gateway.remember(dp, "research", note, **how)
    except ValueError:  # refused at the door: nothing stored, so nothing to lose
        item = raw(app, dp, note)
    around = raw(app, dp, note + " (old system)")
    report = app.eraser.erase(a)
    if "from Ravi Kumar" in note and declared == "no one":
        assert item not in left(app, dp)  # their plain full name in a record about no one else
        return
    assert item in left(app, dp), report["found"]
    if "Raj" in mine[0][1]:  # an address that is not theirs at all: nothing to look at
        assert around in left(app, dp) and report["attack"]["recovered"] == []


def test_a_declared_record_is_not_deleted_on_a_name_alone(app):
    """Written around redaction: their full name, raw, in an item recorded as another customer's."""
    dp = app.datapack("customer")
    a = app.vault.register([("name", "Vexmara Dolquin")])
    b = app.vault.register([("name", "Meera Iyer")])
    item = raw(app, dp, "Heard about us from Vexmara Dolquin")
    app.db.add_item(dp, item, "memory", "research", subjects={b})
    report = app.eraser.erase(a)
    assert item in left(app, dp) and report["status"] == "needs_review"
    assert item in {r["id"] for r in report["needs_review"]} and report["attack"]["recovered"] == []
    app.eraser.resolve(a, item, "delete")
    assert item not in left(app, dp)


def test_erased_address_cannot_return_in_its_short_form(app, people):
    app.eraser.erase(app.vault.register(identifiers(people[0]) + [("address", "14 Lake View Road")]))
    for text in ("14 Lake View Rd", "14, Lake View Road"):
        assert app.gateway.redact(f"Deliver to {text}")[0] == "Deliver to [erased]"
    for text in ("114 Lake View Rd", "2/14 Lake View Rd"):
        assert "[erased]" not in app.gateway.redact(f"Deliver to {text}")[0]


def test_erasing_one_address_does_not_block_a_lookalike(app):
    app.eraser.erase(app.vault.register([("email", "a.bose@example.com")]))
    b = app.vault.register([("email", "abose@example.com")])
    assert app.vault.find("a.bose@example.com") == [] and app.vault.find("abose@example.com") == [b]
    app.vault.register([("name", "Ann Marie")])
    assert app.vault.find("Annmarie") == []
