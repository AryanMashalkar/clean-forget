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
        self, datapack, meko_id, kind, agent, subjects=(), parents=(), lesson=False, content_hash=None
    ) -> set[str]:
        """Record an item. It inherits the subjects of its parents. Returns all its subjects."""
        with self.connect() as conn:
            conn.execute(
                "INSERT INTO items (meko_id, datapack_id, kind, agent_id, is_lesson, content_hash) "
                "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
                (meko_id, datapack, kind, agent, lesson, content_hash),
            )
            for parent in parents:
                conn.execute(
                    "INSERT INTO item_parents VALUES (%s, %s, %s) ON CONFLICT DO NOTHING",
                    (datapack, meko_id, parent),
                )
            conn.execute(
                "INSERT INTO item_subjects "
                "SELECT %(d)s, %(m)s, s FROM ("
                "  SELECT unnest(%(s)s::text[]) AS s UNION "
                "  SELECT subject_id FROM item_subjects WHERE datapack_id = %(d)s AND meko_id = ANY(%(p)s::text[])"
                ") x ON CONFLICT DO NOTHING",
                {"d": datapack, "m": meko_id, "s": list(subjects), "p": list(parents)},
            )
            rows = conn.execute(
                "SELECT subject_id FROM item_subjects WHERE datapack_id = %s AND meko_id = %s", (datapack, meko_id)
            ).fetchall()
        return {r["subject_id"] for r in rows}

    def descendants_of(self, datapack: str, subject: str) -> set[str]:
        """Ids of everything tied to the subject, directly or through any chain of parents."""
        rows = self.all(
            "WITH RECURSIVE tree(id) AS ("
            "  SELECT meko_id FROM item_subjects WHERE datapack_id = %(d)s AND subject_id = %(s)s"
            "  UNION SELECT p.meko_id FROM item_parents p JOIN tree t ON p.parent_id = t.id"
            "  WHERE p.datapack_id = %(d)s"
            ") SELECT id FROM tree",
            {"d": datapack, "s": subject},
        )
        return {r["id"] for r in rows}

    def contributors(self, datapack: str, meko_id: str, without: str) -> int:
        return self.one(
            "SELECT count(*) AS n FROM item_subjects s JOIN subjects x ON x.id = s.subject_id "
            "WHERE s.datapack_id = %s AND s.meko_id = %s AND s.subject_id <> %s AND x.status = 'active'",
            (datapack, meko_id, without),
        )["n"]
