from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field


class TaskState(StrEnum):
    PLANNING = "planning"
    READY = "ready"
    PENDING = "pending"
    RUNNING = "running"
    WAITING_FOR_CONFIRMATION = "waiting_for_confirmation"
    WAITING_FOR_USER = "waiting_for_user"
    PAUSED = "paused"
    RETRYING = "retrying"
    FAILED = "failed"
    COMPLETED = "completed"
    CANCELLED = "cancelled"


class PermissionLevel(StrEnum):
    READ_ONLY = "read_only"
    SAFE = "safe"
    CONFIRMATION_REQUIRED = "confirmation_required"
    CONFIRM = "confirmation_required"  # compatibility alias
    HIGH_RISK = "high_risk"
    DANGEROUS = "high_risk"  # compatibility alias
    BLOCKED = "blocked"


class StepState(StrEnum):
    PLANNING = "planning"
    PENDING = "pending"
    READY = "ready"
    RUNNING = "running"
    WAITING_FOR_CONFIRMATION = "waiting_for_confirmation"
    WAITING_FOR_USER = "waiting_for_user"
    RETRYING = "retrying"
    COMPLETED = "completed"
    FAILED = "failed"
    SKIPPED = "skipped"
    CANCELLED = "cancelled"


class FailureType(StrEnum):
    TOOL_ERROR = "tool_error"
    TIMEOUT = "timeout"
    PERMISSION_DENIED = "permission_denied"
    VALIDATION_ERROR = "validation_error"
    DEPENDENCY_FAILED = "dependency_failed"
    EXTERNAL_SERVICE_ERROR = "external_service_error"
    BROWSER_ERROR = "browser_error"
    PROCESS_ERROR = "process_error"
    USER_CANCELLED = "user_cancelled"
    UNKNOWN_ERROR = "unknown_error"


class PlanStep(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    sequence: int = 1
    description: str
    agent: str = "general"
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    state: StepState = StepState.PENDING
    attempt_count: int = 0
    max_attempts: int = 2
    started_at: datetime | None = None
    completed_at: datetime | None = None
    result: dict[str, Any] | None = None
    error: str | None = None
    verification: dict[str, Any] | None = None
    depends_on: list[str] = Field(default_factory=list)


class Plan(BaseModel):
    goal: str
    steps: list[PlanStep]


class Task(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    command: str
    user_request: str | None = None
    state: TaskState = TaskState.PENDING
    plan: Plan | None = None
    current_step: int = 0
    summary: str | None = None
    error: str | None = None
    result: dict[str, Any] | None = None
    agent_name: str = "general"
    timeout_seconds: int = Field(default=3600)
    replans_count: int = 0
    max_replans: int = 3
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class ToolResult(BaseModel):
    success: bool
    content: str
    data: dict[str, Any] = Field(default_factory=dict)
    error_code: str | None = None


class ExecutionResult(BaseModel):
    task: Task
    tool_results: list[ToolResult] = Field(default_factory=list)


class ScheduledJob(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid4()))
    command: str
    interval_seconds: int = Field(ge=10, le=31_536_000)
    next_run_at: datetime
    enabled: bool = True
    last_task_id: str | None = None
    last_error: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
