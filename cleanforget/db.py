"""PostgreSQL: connections, schema, the lineage graph and the erasure lock."""

import uuid
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

SCHEMA = (Path(__file__).parent / "schema.sql").read_text()
# Writers hold this shared, an erasure exclusively: nothing about a subject lands mid-erasure.
_LOCK = 0x636C6561


def fresh_url(url: str, prefix: str) -> str:
    """A connection string bound to a new, empty schema (demo, tests, benchmark)."""
    schema = f"{prefix}_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute(f'CREATE SCHEMA "{schema}"')
    return f"{url} options=-csearch_path={schema}"


class DB:
    def __init__(self, url: str):
        self.url = url
        with self.connect() as conn:
            # Concurrent CREATE TABLE IF NOT EXISTS can still collide, so serialise it.
            conn.execute("SELECT pg_advisory_xact_lock(%s)", (_LOCK + 1,))
            conn.execute(SCHEMA)

    def connect(self):
        return psycopg.connect(self.url, row_factory=dict_row)

    @contextmanager
    def lock(self, exclusive: bool = False):
        suffix = "" if exclusive else "_shared"
        with psycopg.connect(self.url, autocommit=True) as conn:
            conn.execute(f"SELECT pg_advisory_lock{suffix}(%s)", (_LOCK,))
            yield

    def all(self, sql: str, params=()) -> list[dict]:
        with self.connect() as conn:
            return conn.execute(sql, params).fetchall()

    def one(self, sql: str, params=()) -> dict | None:
        rows = self.all(sql, params)
        return rows[0] if rows else None

    def run(self, sql: str, params=()) -> None:
        with self.connect() as conn:
            conn.execute(sql, params)

    # -- lineage ------------------------------------------------------------------------------

    def datapacks(self, role: str | None = None) -> list[str]:
        rows = self.all("SELECT id FROM datapacks WHERE %s::text IS NULL OR role = %s", (role, role))
        return [r["id"] for r in rows]

    def add_item(
        self, datapack, meko_id, kind, agent, subjects=(), parents=(), lesson=False, content_hash=None, weak=(),
        unattributed=False, flagged=False,
    ) -> None:
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO items (meko_id, datapack_id, kind, agent_id, is_lesson, content_hash) "
                "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                (meko_id, datapack, kind, agent, lesson, content_hash),
            )
            if flagged:
                conn.execute("INSERT INTO flags VALUES (%s, %s) ON CONFLICT DO NOTHING", (datapack, meko_id))
            if unattributed:
                conn.execute(
                    "INSERT INTO unattributed VALUES (%s, %s) ON CONFLICT DO NOTHING", (datapack, meko_id)
                )
            for table, column, values in (
                ("item_parents", "parent_id", parents),
                ("item_subjects", "subject_id", subjects),
                ("weak_mentions", "subject_id", weak),
            ):
                for value in values:
                    conn.execute(
                        f"INSERT INTO {table} (datapack_id, meko_id, {column}) VALUES (%s, %s, %s) "
                        "ON CONFLICT DO NOTHING",
                        (datapack, meko_id, value),
                    )

    def inherited(self, datapack: str, ids) -> set[str]:
        """Subjects of these items and of everything they were derived from."""
        rows = self.all(
            "WITH RECURSIVE up(id) AS ("
            "  SELECT unnest(%(m)s::text[])"
            "  UNION SELECT p.parent_id FROM item_parents p JOIN up ON p.meko_id = up.id"
            "  WHERE p.datapack_id = %(d)s"
            ") SELECT DISTINCT s.subject_id FROM item_subjects s JOIN up ON s.meko_id = up.id "
            "WHERE s.datapack_id = %(d)s",
            {"d": datapack, "m": list(ids)},
        )
        return {r["subject_id"] for r in rows}

    def descendants_of(self, datapack: str, *subjects: str) -> set[str]:
        """Ids of everything tied to the subjects, directly or through any chain of parents."""
        rows = self.all(
            "WITH RECURSIVE tree(id) AS ("
            "  SELECT meko_id FROM item_subjects WHERE datapack_id = %(d)s AND subject_id = ANY(%(s)s)"
            "  UNION SELECT p.meko_id FROM item_parents p JOIN tree t ON p.parent_id = t.id"
            "  WHERE p.datapack_id = %(d)s"
            ") SELECT id FROM tree",
            {"d": datapack, "s": list(subjects)},
        )
        return {r["id"] for r in rows}

    def contributors(self, datapack: str, meko_id: str, without: str) -> int:
        others = self.inherited(datapack, [meko_id]) - {without}
        return self.one(
            "SELECT count(*) AS n FROM subjects WHERE id = ANY(%s) AND status = 'active'", (list(others),)
        )["n"]
