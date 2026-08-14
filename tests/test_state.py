import pytest

from jarvis.domain.models import Task, TaskState
from jarvis.domain.state_machine import transition_task


def test_task_state_transitions_are_explicit() -> None:
    task = Task(command="x")
    transition_task(task, TaskState.RUNNING)
    transition_task(task, TaskState.COMPLETED)
    assert task.state == TaskState.COMPLETED
    with pytest.raises(ValueError):
        transition_task(task, TaskState.RUNNING)
