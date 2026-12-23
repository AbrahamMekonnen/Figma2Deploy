"""Pipeline progress, built only from events."""
import json
import sqlite3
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


class StatusStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS pipelines "
            "(id TEXT PRIMARY KEY, name TEXT, stage TEXT, details TEXT, created_at TEXT, updated_at TEXT)"
        )

    def create(self, pipeline_id: str, name: str) -> None:
        now = datetime.now(timezone.utc).isoformat()
        self.db.execute("INSERT INTO pipelines VALUES (?, ?, 'interpreting', '{}', ?, ?)", (pipeline_id, name, now, now))

    def apply(self, topic: Topic, event: dict) -> None:
        current = self.get(event.get("pipeline_id", ""))
        if not current:
            return
        stage, details = interpret(topic, event)
        # Kafka may redeliver an old event. Progress never goes backwards.
        if current["stage"] in ("completed", "failed") or ORDER.index(stage) < ORDER.index(current["stage"]):
            return
        self.db.execute(
            "UPDATE pipelines SET stage = ?, details = ?, updated_at = ? WHERE id = ?",
            (stage, json.dumps({**current["details"], **details}), datetime.now(timezone.utc).isoformat(), current["id"]),
        )

    def get(self, pipeline_id: str) -> dict | None:
        row = self.db.execute("SELECT id, name, stage, details, created_at, updated_at FROM pipelines WHERE id = ?", (pipeline_id,)).fetchone()
        if not row:
            return None
        result = dict(zip(("id", "name", "stage", "details", "created_at", "updated_at"), row))
        result["details"] = json.loads(result["details"])
        return result
