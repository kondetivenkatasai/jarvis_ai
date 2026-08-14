from __future__ import annotations

from datetime import UTC, datetime

from jarvis.domain.models import Task, TaskState

_TRANSITIONS: dict[TaskState, set[TaskState]] = {
    TaskState.PLANNING: {TaskState.READY, TaskState.RUNNING, TaskState.FAILED, TaskState.CANCELLED},
    TaskState.READY: {TaskState.RUNNING, TaskState.PAUSED, TaskState.CANCELLED},
    TaskState.PENDING: {TaskState.PLANNING, TaskState.READY, TaskState.RUNNING, TaskState.FAILED, TaskState.CANCELLED},
    TaskState.RUNNING: {
        TaskState.WAITING_FOR_CONFIRMATION,
        TaskState.WAITING_FOR_USER,
        TaskState.PAUSED,
        TaskState.RETRYING,
        TaskState.COMPLETED,
        TaskState.FAILED,
        TaskState.CANCELLED,
    },
    TaskState.WAITING_FOR_CONFIRMATION: {TaskState.RUNNING, TaskState.CANCELLED, TaskState.FAILED},
    TaskState.WAITING_FOR_USER: {TaskState.RUNNING, TaskState.CANCELLED, TaskState.FAILED},
    TaskState.PAUSED: {TaskState.RUNNING, TaskState.CANCELLED},
    TaskState.RETRYING: {TaskState.RUNNING, TaskState.FAILED, TaskState.CANCELLED},
    TaskState.COMPLETED: set(),
    TaskState.FAILED: set(),
    TaskState.CANCELLED: set(),
}


def transition_task(task: Task, target: TaskState) -> None:
    if task.state == target:
        return
    valid_targets = _TRANSITIONS.get(task.state, set())
    if target not in valid_targets:
        raise ValueError(f"Cannot transition task from {task.state} to {target}")
    task.state = target
    task.updated_at = datetime.now(UTC)
