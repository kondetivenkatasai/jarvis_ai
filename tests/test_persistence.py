from jarvis.application.factory import create_persistent_state, create_runtime
from jarvis.config import Settings
from jarvis.domain.models import TaskState
from jarvis.storage.sqlite import SQLiteStore


def test_persistent_memory_can_search_and_forget(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "jarvis.sqlite3")
    store.remember("user.name", "Ada Lovelace")
    store.remember("user.city", "London")
    assert store.search("ada") == [("user.name", "Ada Lovelace")]
    assert store.forget("user.city")
    assert store.recall("user.city") is None
    store.close()


def test_task_history_survives_a_new_runtime(tmp_path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    first = create_runtime(settings)
    completed = first.run("calculate 6 * 7").task
    assert completed.state == TaskState.COMPLETED
    first.store.close()

    second = create_runtime(settings)
    state = create_persistent_state(second)
    restored = state.task(completed.id)
    assert restored is not None
    assert restored.summary == "42"
    assert state.recent_tasks()[0].id == completed.id
    second.store.close()


def test_persistent_state_validates_empty_memory_key(tmp_path) -> None:
    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"))
    state = create_persistent_state(runtime)
    try:
        state.remember("  ", "value")
    except ValueError as exc:
        assert "key" in str(exc).lower()
    else:
        raise AssertionError("Expected validation error")
    runtime.store.close()
