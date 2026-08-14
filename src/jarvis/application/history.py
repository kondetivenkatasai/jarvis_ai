from jarvis.domain.models import Task, TaskState
from jarvis.memory.memory import PersistentMemory
from jarvis.storage.sqlite import SQLiteStore


class PersistentAssistantState:
    """Application facade for long-term memory and durable task history."""

    def __init__(self, memory: PersistentMemory, tasks: SQLiteStore) -> None:
        self._memory = memory
        self._tasks = tasks

    def remember(self, key: str, value: str) -> None:
        key = key.strip()
        if not key:
            raise ValueError("Memory key cannot be empty")
        self._memory.remember(key, value)

    def recall(self, key: str) -> str | None:
        return self._memory.recall(key.strip())

    def search_memories(self, query: str, limit: int = 10) -> list[tuple[str, str]]:
        return self._memory.search(query.strip(), limit)

    def forget(self, key: str) -> bool:
        return self._memory.forget(key.strip())

    def recent_tasks(self, limit: int = 20, state: TaskState | None = None) -> list[Task]:
        return self._tasks.list_tasks(limit, state.value if state else None)

    def task(self, task_id: str) -> Task | None:
        return self._tasks.get_task(task_id)
