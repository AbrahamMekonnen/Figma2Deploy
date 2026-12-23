"""Pipeline progress, built only from events."""
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from shared.schemas import Topic

# Receiving an event on a topic means the next stage has begun.
NEXT_STAGE = {
    Topic.FIGMA_INGEST: "interpreting",
    Topic.DESIGN_SPEC: "planning",
    Topic.ARCHITECTURE_PLAN: "generating",
    Topic.CODE_GENERATED: "validating",
}
ORDER = ["interpreting", "planning", "generating", "validating", "deploying", "completed", "failed"]
FINISHED = {"completed", "failed"}


def interpret(topic: Topic, event: dict) -> tuple[str, dict]:
    """The stage and the details that an event stands for."""
    if topic in NEXT_STAGE:
        keys = ("pages", "assets", "routes", "components", "files")
        return NEXT_STAGE[topic], {k: event[k] for k in keys if k in event}
    if topic is Topic.VALIDATION_RESULT:
        details = {k: event.get(k) for k in ("checks", "fix_attempts", "text_coverage", "test_coverage", "visual_match")}
        if event.get("success"):
            return "deploying", details
        errors = event.get("errors") or []
        return "failed", {**details, "error": "The generated code did not pass its checks.", "errors": errors}
    if topic is Topic.DEPLOY_EVENTS:
        return "completed", {k: event.get(k) for k in ("url", "github_url", "skipped")}
    return "failed", {"error": f"{event.get('agent')}: {event.get('error')}"}


SCHEMA = """
CREATE TABLE IF NOT EXISTS pipelines (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, stage TEXT NOT NULL, details TEXT NOT NULL,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS pipeline_stages (
    pipeline_id TEXT NOT NULL REFERENCES pipelines (id), stage TEXT NOT NULL, started_at TEXT NOT NULL,
    PRIMARY KEY (pipeline_id, stage)
);
"""


class _SQLite:
    """For local runs: one file, one process."""

    lock_row = ""  # a transaction locks the whole file

    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
        self.lock = threading.Lock()

    @contextmanager
    def transaction(self):
        with self.lock:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                yield self.db.execute
            except BaseException:
                self.db.execute("ROLLBACK")
                raise
            self.db.execute("COMMIT")

    def close(self) -> None:
        self.db.close()


class _Postgres:
    """For real deployments: several copies of the API share it."""

    lock_row = " FOR UPDATE"

    def __init__(self, url: str):
        from psycopg_pool import ConnectionPool

        self.pool = ConnectionPool(url, min_size=1, max_size=5, open=True)
        self.pool.wait(timeout=60)  # the database may still be starting

    @contextmanager
    def transaction(self):
        with self.pool.connection() as connection:
            yield lambda sql, args=(): connection.execute(sql.replace("?", "%s"), args)

    def close(self) -> None:
        self.pool.close()


class StatusStore:
    def __init__(self, path: Path, database_url: str = ""):
        self.db = _Postgres(database_url) if database_url else _SQLite(path)
        with self.db.transaction() as run:
            if database_url:  # two copies of the API may start at once
                run("SELECT pg_advisory_xact_lock(20261223)")
            for statement in filter(str.strip, SCHEMA.split(";")):
                run(statement)

    def close(self) -> None:
        self.db.close()

    def create(self, pipeline_id: str, name: str) -> None:
        now = _now()
        with self.db.transaction() as run:
            run("INSERT INTO pipelines VALUES (?, ?, 'interpreting', '{}', ?, ?)", (pipeline_id, name, now, now))
            run("INSERT INTO pipeline_stages VALUES (?, 'interpreting', ?)", (pipeline_id, now))

    def apply(self, topic: Topic, event: dict) -> bool:
        """Returns whether anything changed."""
        pipeline_id = event.get("pipeline_id", "")
        stage, details = interpret(topic, event)
        with self.db.transaction() as run:
            # Locked, because events of one pipeline can reach two copies of the API at once.
            row = run("SELECT stage, details FROM pipelines WHERE id = ?" + self.db.lock_row, (pipeline_id,)).fetchone()
            # Kafka may redeliver an old event. Progress never goes backwards.
            if not row or row[0] in FINISHED or ORDER.index(stage) < ORDER.index(row[0]):
                return False
            now = _now()
            run(
                "UPDATE pipelines SET stage = ?, details = ?, updated_at = ? WHERE id = ?",
                (stage, json.dumps({**json.loads(row[1]), **details}), now, pipeline_id),
            )
            run("INSERT INTO pipeline_stages VALUES (?, ?, ?) ON CONFLICT DO NOTHING", (pipeline_id, stage, now))
            return True

    def get(self, pipeline_id: str) -> dict | None:
        with self.db.transaction() as run:
            row = run("SELECT id, name, stage, details, created_at, updated_at FROM pipelines WHERE id = ?", (pipeline_id,)).fetchone()
            if not row:
                return None
            stages = run("SELECT stage, started_at FROM pipeline_stages WHERE pipeline_id = ? ORDER BY started_at", (pipeline_id,)).fetchall()
        result = dict(zip(("id", "name", "stage", "details", "created_at", "updated_at"), row))
        return result | {"details": json.loads(result["details"]), "history": [{"stage": s, "started_at": t} for s, t in stages]}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()
