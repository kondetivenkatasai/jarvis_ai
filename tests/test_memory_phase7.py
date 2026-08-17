from __future__ import annotations

from pathlib import Path

from jarvis.application.factory import create_runtime
from jarvis.config import Settings
from jarvis.domain.memory import MemoryCategory
from jarvis.memory.manager import MemoryManager
from jarvis.memory.safety import is_sensitive_memory
from jarvis.storage.sqlite import SQLiteStore


def test_memory_categories_and_structured_metadata(tmp_path: Path) -> None:
    db_path = tmp_path / "test_memory.sqlite3"
    store = SQLiteStore(db_path)
    mgr = MemoryManager(store)

    success, msg, rec = mgr.remember(
        category=MemoryCategory.USER_FACT,
        key="name",
        value="Venkey",
        importance=8,
    )
    assert success is True
    assert rec is not None
    assert rec.type == MemoryCategory.USER_FACT
    assert rec.key == "name"
    assert rec.value == "Venkey"
    assert rec.importance == 8
    assert rec.usage_count == 0


def test_sensitive_memory_rejection(tmp_path: Path) -> None:
    db_path = tmp_path / "test_safety.sqlite3"
    store = SQLiteStore(db_path)
    mgr = MemoryManager(store)

    # API key rejection
    is_sens, msg = is_sensitive_memory("api_key", "sk-1234567890abcdef1234567890")
    assert is_sens is True
    assert "passwords, API keys" in msg or "credentials" in msg

    success, msg, rec = mgr.remember("USER_FACT", "api_key", "sk-1234567890abcdef1234567890")
    assert success is False
    assert "passwords, API keys" in msg or "credentials" in msg
    assert rec is None

    # Password rejection
    success2, msg2, rec2 = mgr.remember("USER_FACT", "my_password", "supersecret123")
    assert success2 is False


def test_memory_upsert_deduplication(tmp_path: Path) -> None:
    db_path = tmp_path / "test_dedup.sqlite3"
    store = SQLiteStore(db_path)
    mgr = MemoryManager(store)

    # Initial save
    mgr.remember(MemoryCategory.PROJECT, "main project", "D:\\Jarvis")
    records1 = mgr.list_memories()
    assert len(records1) == 1
    assert records1[0].value == "D:\\Jarvis"
    first_id = records1[0].id

    # Update save with slightly different casing/whitespace
    mgr.remember(MemoryCategory.PROJECT, "Main Project", "D:\\Projects\\Jarvis")
    records2 = mgr.list_memories()
    assert len(records2) == 1  # No duplicate record created!
    assert records2[0].id == first_id
    assert records2[0].value == "D:\\Projects\\Jarvis"


def test_hybrid_memory_search(tmp_path: Path) -> None:
    db_path = tmp_path / "test_search.sqlite3"
    store = SQLiteStore(db_path)
    mgr = MemoryManager(store)

    mgr.remember(MemoryCategory.ALIAS, "PrepMap", "https://prep-map.vercel.app/")
    mgr.remember(MemoryCategory.PROJECT, "Jarvis", "D:\\Jarvis")
    mgr.remember(MemoryCategory.USER_PREFERENCE, "backend_language", "Python")

    # Search for PrepMap alias
    results = mgr.search("PrepMap")
    assert len(results) >= 1
    top_rec, score = results[0]
    assert top_rec.key == "PrepMap"
    assert top_rec.value == "https://prep-map.vercel.app/"
    assert score > 0.3


def test_alias_resolution_and_preplanning(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, workspace_root=tmp_path)
    runtime = create_runtime(settings)
    mgr = runtime.memory_manager

    mgr.remember(MemoryCategory.ALIAS, "PrepMap", "https://prep-map.vercel.app/")
    mgr.remember(MemoryCategory.PROJECT, "main project", "D:\\Jarvis")

    # Verify alias resolution
    assert mgr.resolve_alias("PrepMap") == "https://prep-map.vercel.app/"
    assert mgr.resolve_alias("main project") == "D:\\Jarvis"

    # Test pre-planning for alias URL
    plan1 = runtime.planner.plan("Open PrepMap.", ["open_url", "open_application"], [])
    assert plan1.steps[0].tool_name == "open_url"
    assert plan1.steps[0].arguments["url"] == "https://prep-map.vercel.app/"

    # Test pre-planning for alias folder
    plan2 = runtime.planner.plan("Open my main project.", ["open_folder", "open_application"], [])
    assert plan2.steps[0].tool_name == "open_folder"
    assert plan2.steps[0].arguments["path"] == "D:\\Jarvis"


def test_memory_persistence_across_runtime_recreation(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    settings = Settings(data_dir=data_dir, workspace_root=tmp_path)

    # Session 1: Remember fact & alias
    runtime1 = create_runtime(settings)
    runtime1.memory_manager.remember(MemoryCategory.USER_FACT, "name", "Venkey")
    runtime1.memory_manager.remember(MemoryCategory.ALIAS, "PrepMap", "https://prep-map.vercel.app/")
    runtime1.store.close()

    # Session 2: New AgentRuntime instance
    runtime2 = create_runtime(settings)
    recs = runtime2.memory_manager.list_memories()
    assert len(recs) == 2
    keys = {r.key for r in recs}
    assert "name" in keys
    assert "PrepMap" in keys
    assert runtime2.memory_manager.resolve_alias("PrepMap") == "https://prep-map.vercel.app/"
