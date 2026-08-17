from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from jarvis.domain.memory import MemoryCategory, MemoryRecord
from jarvis.memory.safety import is_sensitive_memory
from jarvis.memory.vector_memory import VectorMemoryStore
from jarvis.storage.sqlite import SQLiteStore

logger = logging.getLogger("jarvis.memory.manager")


def _timestamp() -> str:
    return datetime.now(UTC).isoformat()


def canonicalize_key(key: str) -> str:
    """Normalize key string for consistent indexing and lookup."""
    k = key.strip().lower()
    for prefix in ("my ", "the ", "our "):
        if k.startswith(prefix):
            k = k[len(prefix):].strip()
    return k


class MemoryManager:
    """Central manager for persistent memory, vector search, alias resolution, and security checks."""

    def __init__(self, store: SQLiteStore, vector_store: VectorMemoryStore | None = None) -> None:
        self.store = store
        self.vector_store = vector_store or VectorMemoryStore(store)

    def remember(
        self,
        category: MemoryCategory | str,
        key: str,
        value: str,
        importance: int = 5,
        confidence: float = 1.0,
        source: str = "user_explicit",
        metadata: dict[str, Any] | None = None,
    ) -> tuple[bool, str, MemoryRecord | None]:
        """Store or update a persistent memory record.

        Validates safety, canonicalizes keys, and updates vector embeddings.
        Returns (success: bool, message: str, record: MemoryRecord | None).
        """
        # Safety Check
        is_sens, sens_msg = is_sensitive_memory(key, value)
        if is_sens:
            logger.warning("REJECTED_SENSITIVE_MEMORY key=%s", key)
            return False, sens_msg, None

        cat_enum = MemoryCategory(category) if isinstance(category, str) else category
        canon_key = canonicalize_key(key)
        now = _timestamp()

        # Check existing record for deduplication / update
        existing_dict = self.store.get_record_by_key(canon_key) or self.store.get_record_by_key(key)
        if existing_dict:
            rec_id = existing_dict["id"]
            created_at = existing_dict["created_at"]
            usage_count = existing_dict.get("usage_count", 0)
        else:
            rec_id = f"mem_{uuid.uuid4().hex[:10]}"
            created_at = now
            usage_count = 0

        record = MemoryRecord(
            id=rec_id,
            type=cat_enum,
            key=key.strip(),
            value=value.strip(),
            source=source,
            created_at=created_at,
            updated_at=now,
            confidence=max(0.0, min(1.0, confidence)),
            importance=max(1, min(10, importance)),
            last_used_at=now,
            usage_count=usage_count,
            metadata=metadata or {},
        )

        # Save to SQLite structured_memories table
        self.store.save_record(record)

        # Mirror to legacy memories table and update vector embedding
        try:
            self.vector_store.remember(canon_key, f"[{cat_enum.value}] {key}: {value}")
            if key != canon_key:
                self.vector_store.remember(key, f"[{cat_enum.value}] {key}: {value}")
        except Exception as exc:
            logger.warning("Vector memory update warning: %s", exc)

        logger.info("MEMORY_SAVED id=%s type=%s key=%s", record.id, record.type.value, record.key)
        return True, f"Remembered '{key}': {value}", record

    def forget(self, key_or_id: str) -> bool:
        """Remove a memory by key or ID."""
        clean = key_or_id.strip()
        canon = canonicalize_key(clean)

        deleted = False
        # Delete from structured_memories
        if self.store.delete_record(clean) or self.store.delete_record(canon):
            deleted = True

        # Delete from legacy memories and vector embeddings
        self.vector_store.forget(clean)
        self.vector_store.forget(canon)

        if deleted:
            logger.info("MEMORY_FORGOTTEN key_or_id=%s", key_or_id)
        return deleted

    def list_memories(self, category: MemoryCategory | str | None = None) -> list[MemoryRecord]:
        """List all stored structured memory records."""
        cat_str = category.value if isinstance(category, MemoryCategory) else category
        records_dict = self.store.list_records(category=cat_str)
        return [MemoryRecord.model_validate(d) for d in records_dict]

    def search(
        self,
        query: str,
        category: MemoryCategory | str | None = None,
        top_k: int = 5,
        min_score: float = 0.0,
    ) -> list[tuple[MemoryRecord, float]]:
        """Multi-faceted hybrid memory search (exact key + SQL LIKE + vector cosine similarity).

        Ranks by combined score:
        score = (vector_sim * 0.5) + (exact_match * 0.3) + (importance / 10 * 0.1) + (confidence * 0.1)
        """
        if not query or not query.strip():
            return []

        clean_q = query.strip()
        canon_q = canonicalize_key(clean_q)
        cat_str = category.value if isinstance(category, MemoryCategory) else category

        # Fetch all candidate records
        all_records = self.list_memories(category=cat_str)
        if not all_records:
            return []

        # Perform vector similarity search
        vector_sims: dict[str, float] = {}
        try:
            sim_results = self.vector_store.similarity_search(clean_q, top_k=20)
            for k, _, score in sim_results:
                vector_sims[k] = max(vector_sims.get(k, 0.0), score)
                vector_sims[canonicalize_key(k)] = max(vector_sims.get(canonicalize_key(k), 0.0), score)
        except Exception:
            pass

        scored_records: list[tuple[MemoryRecord, float]] = []
        for rec in all_records:
            rec_canon = canonicalize_key(rec.key)
            rec_val_lower = rec.value.lower()

            # 1. Exact Match Score (0.0 to 1.0)
            exact_score = 0.0
            if canon_q == rec_canon or clean_q.lower() == rec.key.lower():
                exact_score = 1.0
            elif canon_q in rec_canon or rec_canon in canon_q or clean_q.lower() in rec_val_lower:
                exact_score = 0.6

            # 2. Vector Similarity Score (0.0 to 1.0)
            vec_score = max(vector_sims.get(rec.key, 0.0), vector_sims.get(rec_canon, 0.0))

            # 3. Combined Score
            total_score = (vec_score * 0.4) + (exact_score * 0.4) + (rec.importance / 10.0 * 0.1) + (rec.confidence * 0.1)

            if total_score >= min_score and (exact_score > 0 or vec_score > 0.1):
                scored_records.append((rec, round(total_score, 3)))

        scored_records.sort(key=lambda x: x[1], reverse=True)
        top_matches = scored_records[:top_k]

        # Touch usage for top matches
        for rec, _ in top_matches:
            self.store.touch_record_usage(rec.id)

        return top_matches

    def resolve_alias(self, term: str) -> str | None:
        """Resolve a string term against stored ALIAS, PROJECT, and USER_FACT records.

        Returns target resolved string if alias found, or None.
        """
        if not term or not term.strip():
            return None

        clean_term = term.strip()
        canon_term = canonicalize_key(clean_term)

        records = self.list_memories()
        for rec in records:
            if rec.type in {MemoryCategory.ALIAS, MemoryCategory.PROJECT, MemoryCategory.USER_FACT, MemoryCategory.TASK_CONTEXT}:
                rec_canon = canonicalize_key(rec.key)
                if canon_term == rec_canon or clean_term.lower() == rec.key.lower():
                    return rec.value
                # Check target value if term matches key substring
                if rec_canon in canon_term or canon_term in rec_canon:
                    return rec.value

        return None

    def clear_all(self) -> int:
        """Clear all stored memories."""
        count = self.store.clear_records()
        for rec in self.list_memories():
            self.forget(rec.key)
        return count
