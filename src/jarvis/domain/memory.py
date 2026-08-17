from __future__ import annotations

from enum import Enum, StrEnum
from typing import Any

from pydantic import BaseModel, Field


class MemoryCategory(StrEnum):
    USER_FACT = "USER_FACT"
    USER_PREFERENCE = "USER_PREFERENCE"
    PROJECT = "PROJECT"
    ALIAS = "ALIAS"
    TASK_CONTEXT = "TASK_CONTEXT"
    CONVERSATION_SUMMARY = "CONVERSATION_SUMMARY"


class MemoryRecord(BaseModel):
    id: str
    type: MemoryCategory
    key: str
    value: str
    source: str = "user_explicit"
    created_at: str
    updated_at: str
    confidence: float = 1.0
    importance: int = 5
    last_used_at: str = ""
    usage_count: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.type.value if isinstance(self.type, Enum) else str(self.type),
            "key": self.key,
            "value": self.value,
            "source": self.source,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "confidence": self.confidence,
            "importance": self.importance,
            "last_used_at": self.last_used_at,
            "usage_count": self.usage_count,
            "metadata": self.metadata,
        }
