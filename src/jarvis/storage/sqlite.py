from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any

from jarvis.domain.models import ScheduledJob, Task
from jarvis.memory.memory import PersistentMemory


class SQLiteStore(PersistentMemory):
    def __init__(self, database_path: Path) -> None:
        database_path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(database_path, check_same_thread=False)
        self._lock = RLock()
        self._closed = False
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("""CREATE TABLE IF NOT EXISTS memories (
            key TEXT PRIMARY KEY, value TEXT NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL
        )""")
        self.connection.execute("""CREATE TABLE IF NOT EXISTS tasks (
            id TEXT PRIMARY KEY, command TEXT NOT NULL, state TEXT NOT NULL,
            created_at TEXT NOT NULL, updated_at TEXT NOT NULL, payload TEXT NOT NULL
        )""")
        self.connection.execute("""CREATE TABLE IF NOT EXISTS scheduled_jobs (
            id TEXT PRIMARY KEY, enabled INTEGER NOT NULL, next_run_at TEXT NOT NULL,
            payload TEXT NOT NULL
        )""")
        self.connection.execute("""CREATE TABLE IF NOT EXISTS memory_embeddings (
            memory_id TEXT PRIMARY KEY,
            embedding TEXT NOT NULL,
            provider TEXT NOT NULL,
            model TEXT NOT NULL,
            dimension INTEGER NOT NULL,
            created_at TEXT NOT NULL
        )""")
        self.connection.execute("""CREATE TABLE IF NOT EXISTS structured_memories (
            id TEXT PRIMARY KEY,
            type TEXT NOT NULL,
            key TEXT NOT NULL UNIQUE,
            value TEXT NOT NULL,
            source TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            confidence REAL NOT NULL DEFAULT 1.0,
            importance INTEGER NOT NULL DEFAULT 5,
            last_used_at TEXT NOT NULL DEFAULT '',
            usage_count INTEGER NOT NULL DEFAULT 0,
            metadata TEXT NOT NULL DEFAULT '{}'
        )""")
        self._migrate_legacy_schema()
        self.connection.execute("CREATE INDEX IF NOT EXISTS idx_tasks_updated_at ON tasks(updated_at DESC)")
        self.connection.execute("CREATE INDEX IF NOT EXISTS idx_tasks_state ON tasks(state)")
        self.connection.execute("CREATE INDEX IF NOT EXISTS idx_jobs_due ON scheduled_jobs(enabled, next_run_at)")
        self.connection.execute("CREATE INDEX IF NOT EXISTS idx_struct_mem_type ON structured_memories(type)")
        self.connection.execute("CREATE INDEX IF NOT EXISTS idx_struct_mem_key ON structured_memories(key)")
        self.connection.commit()

    def remember(self, key: str, value: str) -> None:
        timestamp = _timestamp()
        with self._lock:
            self.connection.execute(
                """INSERT INTO memories(key, value, created_at, updated_at) VALUES(?, ?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at""",
                (key, value, timestamp, timestamp),
            )
            self.connection.commit()

    def recall(self, key: str) -> str | None:
        with self._lock:
            row = self.connection.execute("SELECT value FROM memories WHERE key = ?", (key,)).fetchone()
        return None if row is None else str(row[0])

    def search(self, query: str, limit: int = 10) -> list[tuple[str, str]]:
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        escaped = query.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        with self._lock:
            rows = self.connection.execute(
                """SELECT key, value FROM memories
                WHERE key LIKE ? ESCAPE '\\' OR value LIKE ? ESCAPE '\\'
                ORDER BY updated_at DESC LIMIT ?""",
                (f"%{escaped}%", f"%{escaped}%", limit),
            ).fetchall()
        return [(str(row["key"]), str(row["value"])) for row in rows]

    def forget(self, key: str) -> bool:
        with self._lock:
            self.connection.execute("DELETE FROM memory_embeddings WHERE memory_id = ?", (key,))
            cursor = self.connection.execute("DELETE FROM memories WHERE key = ?", (key,))
            self.connection.commit()
        return cursor.rowcount > 0

    def save_embedding(
        self, key: str, embedding: list[float], provider: str, model: str, dimension: int
    ) -> None:
        timestamp = _timestamp()
        encoded = json.dumps(embedding)
        with self._lock:
            self.connection.execute(
                """INSERT INTO memory_embeddings(memory_id, embedding, provider, model, dimension, created_at)
                VALUES(?, ?, ?, ?, ?, ?)
                ON CONFLICT(memory_id) DO UPDATE SET embedding=excluded.embedding, provider=excluded.provider,
                model=excluded.model, dimension=excluded.dimension, created_at=excluded.created_at""",
                (key, encoded, provider, model, dimension, timestamp),
            )
            self.connection.commit()

    def get_embedding(self, key: str) -> list[float] | None:
        with self._lock:
            row = self.connection.execute("SELECT embedding FROM memory_embeddings WHERE memory_id = ?", (key,)).fetchone()
        if row is None:
            return None
        try:
            val = json.loads(str(row["embedding"]))
            return [float(x) for x in val] if isinstance(val, list) else None
        except Exception:
            return None

    def get_all_embeddings(self) -> list[tuple[str, str, list[float], str]]:
        """Return list of (key, value, embedding_vector, provider_name) for all stored memories."""
        with self._lock:
            rows = self.connection.execute(
                """SELECT m.key, m.value, e.embedding, e.provider
                FROM memories m JOIN memory_embeddings e ON m.key = e.memory_id"""
            ).fetchall()
        result: list[tuple[str, str, list[float], str]] = []
        for row in rows:
            try:
                vec = [float(x) for x in json.loads(str(row["embedding"]))]
                result.append((str(row["key"]), str(row["value"]), vec, str(row["provider"])))
            except Exception:
                continue
        return result

    def delete_embedding(self, key: str) -> bool:
        with self._lock:
            cursor = self.connection.execute("DELETE FROM memory_embeddings WHERE memory_id = ?", (key,))
            self.connection.commit()
        return cursor.rowcount > 0

    def save_task(self, task: Task) -> None:
        task.updated_at = datetime.now(UTC)
        with self._lock:
            self.connection.execute(
                """INSERT INTO tasks(id, command, state, created_at, updated_at, payload)
                VALUES(?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET command=excluded.command, state=excluded.state,
                updated_at=excluded.updated_at, payload=excluded.payload""",
                (task.id, task.command, task.state.value, task.created_at.isoformat(), task.updated_at.isoformat(), task.model_dump_json()),
            )
            self.connection.commit()

    def get_task(self, task_id: str) -> Task | None:
        with self._lock:
            row = self.connection.execute("SELECT payload FROM tasks WHERE id = ?", (task_id,)).fetchone()
        return None if row is None else Task.model_validate_json(str(row["payload"]))

    def list_tasks(self, limit: int = 20, state: str | None = None) -> list[Task]:
        if limit < 1 or limit > 100:
            raise ValueError("limit must be between 1 and 100")
        with self._lock:
            if state is None:
                rows = self.connection.execute("SELECT payload FROM tasks ORDER BY updated_at DESC LIMIT ?", (limit,)).fetchall()
            else:
                rows = self.connection.execute("SELECT payload FROM tasks WHERE state = ? ORDER BY updated_at DESC LIMIT ?", (state, limit)).fetchall()
        return [Task.model_validate_json(str(row["payload"])) for row in rows]

    def save_job(self, job: ScheduledJob) -> None:
        job.updated_at = datetime.now(UTC)
        with self._lock:
            self.connection.execute(
            """INSERT INTO scheduled_jobs(id, enabled, next_run_at, payload) VALUES(?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET enabled=excluded.enabled, next_run_at=excluded.next_run_at,
            payload=excluded.payload""",
            (job.id, int(job.enabled), job.next_run_at.isoformat(), job.model_dump_json()),
            )
            self.connection.commit()

    def get_job(self, job_id: str) -> ScheduledJob | None:
        with self._lock:
            row = self.connection.execute("SELECT payload FROM scheduled_jobs WHERE id = ?", (job_id,)).fetchone()
        return None if row is None else ScheduledJob.model_validate_json(str(row["payload"]))

    def list_jobs(self, enabled_only: bool = False) -> list[ScheduledJob]:
        query = "SELECT payload FROM scheduled_jobs" + (" WHERE enabled = 1" if enabled_only else "") + " ORDER BY next_run_at"
        with self._lock:
            rows = self.connection.execute(query).fetchall()
        return [ScheduledJob.model_validate_json(str(row["payload"])) for row in rows]

    def due_jobs(self, now: datetime) -> list[ScheduledJob]:
        with self._lock:
            rows = self.connection.execute(
                "SELECT payload FROM scheduled_jobs WHERE enabled = 1 AND next_run_at <= ? ORDER BY next_run_at",
                (now.isoformat(),),
            ).fetchall()
        return [ScheduledJob.model_validate_json(str(row["payload"])) for row in rows]

    def cancel_job(self, job_id: str) -> bool:
        job = self.get_job(job_id)
        if job is None:
            return False
        job.enabled = False
        self.save_job(job)
        return True

    def save_record(self, record: Any) -> None:
        rec_dict = record.to_dict() if hasattr(record, "to_dict") else dict(record)
        meta_str = json.dumps(rec_dict.get("metadata", {}))
        with self._lock:
            self.connection.execute(
                """INSERT INTO structured_memories(
                    id, type, key, value, source, created_at, updated_at,
                    confidence, importance, last_used_at, usage_count, metadata
                ) VALUES(?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    key=excluded.key,
                    type=excluded.type,
                    value=excluded.value,
                    source=excluded.source,
                    updated_at=excluded.updated_at,
                    confidence=excluded.confidence,
                    importance=excluded.importance,
                    last_used_at=excluded.last_used_at,
                    usage_count=excluded.usage_count,
                    metadata=excluded.metadata""",
                (
                    rec_dict["id"], str(rec_dict["type"]), rec_dict["key"], rec_dict["value"],
                    rec_dict["source"], rec_dict["created_at"], rec_dict["updated_at"],
                    float(rec_dict["confidence"]), int(rec_dict["importance"]),
                    rec_dict["last_used_at"], int(rec_dict["usage_count"]), meta_str
                )
            )
            self.connection.commit()

    def get_record_by_key(self, key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self.connection.execute(
                "SELECT * FROM structured_memories WHERE key = ?", (key,)
            ).fetchone()
        if not row:
            return None
        return self._row_to_record_dict(row)

    def get_record_by_id(self, record_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self.connection.execute(
                "SELECT * FROM structured_memories WHERE id = ?", (record_id,)
            ).fetchone()
        if not row:
            return None
        return self._row_to_record_dict(row)

    def list_records(self, category: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            if category:
                rows = self.connection.execute(
                    "SELECT * FROM structured_memories WHERE type = ? ORDER BY updated_at DESC", (category,)
                ).fetchall()
            else:
                rows = self.connection.execute(
                    "SELECT * FROM structured_memories ORDER BY updated_at DESC"
                ).fetchall()
        return [self._row_to_record_dict(r) for r in rows]

    def delete_record(self, key_or_id: str) -> bool:
        with self._lock:
            cursor = self.connection.execute(
                "DELETE FROM structured_memories WHERE key = ? OR id = ?", (key_or_id, key_or_id)
            )
            self.connection.commit()
        return cursor.rowcount > 0

    def clear_records(self) -> int:
        with self._lock:
            cursor = self.connection.execute("DELETE FROM structured_memories")
            self.connection.commit()
        return cursor.rowcount

    def touch_record_usage(self, record_id: str) -> None:
        now = _timestamp()
        with self._lock:
            self.connection.execute(
                "UPDATE structured_memories SET usage_count = usage_count + 1, last_used_at = ? WHERE id = ?",
                (now, record_id)
            )
            self.connection.commit()

    def _row_to_record_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        meta = {}
        try:
            meta = json.loads(str(row["metadata"]))
        except Exception:
            meta = {}
        return {
            "id": str(row["id"]),
            "type": str(row["type"]),
            "key": str(row["key"]),
            "value": str(row["value"]),
            "source": str(row["source"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
            "confidence": float(row["confidence"]),
            "importance": int(row["importance"]),
            "last_used_at": str(row["last_used_at"]),
            "usage_count": int(row["usage_count"]),
            "metadata": meta,
        }

    def close(self) -> None:
        with self._lock:
            if not getattr(self, "_closed", False):
                self._closed = True
                if hasattr(self, "connection") and self.connection is not None:
                    try:
                        self.connection.close()
                    except Exception:
                        pass

    def __enter__(self) -> SQLiteStore:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.close()

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    def _migrate_legacy_schema(self) -> None:
        """Upgrade the original Phase 1 schema without losing stored JSON payloads."""
        for table, columns in {
            "memories": {"created_at": "TEXT NOT NULL DEFAULT ''", "updated_at": "TEXT NOT NULL DEFAULT ''"},
            "tasks": {
                "command": "TEXT NOT NULL DEFAULT ''", "state": "TEXT NOT NULL DEFAULT 'pending'",
                "created_at": "TEXT NOT NULL DEFAULT ''", "updated_at": "TEXT NOT NULL DEFAULT ''",
            },
        }.items():
            existing = {str(row["name"]) for row in self.connection.execute(f"PRAGMA table_info({table})")}
            for name, definition in columns.items():
                if name not in existing:
                    self.connection.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")


def _timestamp() -> str:
    return datetime.now(UTC).isoformat()
