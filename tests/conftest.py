"""Tests run against the real local Meko and PostgreSQL. Each test gets its own schema and datapacks."""

import random
import secrets
from pathlib import Path

import pytest

from cleanforget.app import App
from cleanforget.config import Config
from cleanforget.db import fresh_url
from cleanforget.demo import fake_customer, identifiers
from cleanforget.meko import MekoError

TEST_DB = "host=/home/user/pgdata port=5433 user=postgres dbname=cleanforget_test"


@pytest.fixture
def app(tmp_path, monkeypatch):
    for name in ("CF_LLM_URL", "CF_LLM_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    import os

    url = fresh_url(os.environ.get("CF_TEST_DATABASE_URL", TEST_DB), "t")
    services = App(Config(database_url=url, secrets_dir=Path(tmp_path)))
    yield services
    for datapack in services.db.datapacks():
        try:
            services.meko.call("datapack_delete", datapack_id=datapack, conversation_id="0" * 32)
        except MekoError:
            pass


@pytest.fixture
def people():
    rng = random.Random(secrets.randbits(64))
    return [fake_customer(rng) for _ in range(5)]


@pytest.fixture
def world(app, people):
    """Four registered customers with campaign data; the first is the one who will be erased."""

    class World:
        customer = app.datapack("customer")
        brand = app.datapack("brand")
        team = app.team(customer, brand)
        subjects = [app.vault.register(identifiers(p)) for p in people[:4]]
        target, sid = people[0], subjects[0]
        notes = {}

    wishes = ["a morning call about renewal", "a whatsapp discount", "the premium plan", "a festival email"]
    for person, subject, wish in zip(people, World.subjects, wishes):
        World.notes[subject] = World.team.research(
            subject, f"{person['name']} on {person['phone']} asked for {wish} before noon."
        )
    return World
