from __future__ import annotations

import shutil
from pathlib import Path

from jarvis.application.factory import create_runtime
from jarvis.application.process_manager import ProcessManager
from jarvis.config import Settings
from jarvis.domain.models import Task, TaskState


def test_sqlite_connection_closed_after_runtime_shutdown(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    settings = Settings(workspace_root=tmp_path, data_dir=data_dir)
    runtime = create_runtime(settings)
    db_file = data_dir / "jarvis.sqlite3"

    assert db_file.is_file()
    result = runtime.run("calculate 5 + 5")
    assert result.task.state == TaskState.COMPLETED

    runtime.shutdown()

    # Verify that sqlite connection is closed and tmp_path directory can be deleted immediately on Windows
    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_sqlite_connection_closed_after_success(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    settings = Settings(workspace_root=tmp_path, data_dir=data_dir)
    with create_runtime(settings) as runtime:
        result = runtime.run("calculate 12 * 12")
        assert result.task.state == TaskState.COMPLETED

    # Prove directory removal without WinError 32
    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_sqlite_connection_closed_after_failure(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    settings = Settings(workspace_root=tmp_path, data_dir=data_dir)
    with create_runtime(settings) as runtime:
        result = runtime.run("read non_existent_file_xyz.txt")
        assert result.task.state == TaskState.FAILED

    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_sqlite_connection_closed_after_timeout(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    settings = Settings(workspace_root=tmp_path, data_dir=data_dir)
    runtime = create_runtime(settings)
    task = Task(command="test timeout", user_request="test timeout", timeout_seconds=0)

    # Force timeout execution path in orchestrator
    res = runtime.orchestrator._handle_task_timeout(task, [])
    assert res.task.state == TaskState.FAILED
    assert "timed out" in res.task.error.lower()

    runtime.shutdown()
    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_sqlite_connection_closed_after_cancellation(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    settings = Settings(workspace_root=tmp_path, data_dir=data_dir)
    runtime = create_runtime(settings)

    task = Task(command="test cancellation", user_request="test cancellation")
    runtime.store.save_task(task)

    cancelled = runtime.cancel_task(task.id)
    assert cancelled is True

    runtime.shutdown()
    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_runtime_shutdown_is_idempotent(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)

    # Multiple shutdown calls must execute cleanly without raising exceptions
    runtime.shutdown()
    runtime.shutdown()
    runtime.shutdown()

    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_task_cleanup_is_idempotent(tmp_path: Path) -> None:
    pm = ProcessManager()
    jproc = pm.start_process("python -m http.server 8995", tmp_path, log_path=tmp_path / "test.log")

    proc_id = jproc.process_id

    res1 = pm.cleanup_process(proc_id)
    assert res1["stopped"] is True

    # Idempotent cleanup call
    res2 = pm.cleanup_process(proc_id)
    assert res2["stopped"] is False

    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_temp_project_can_be_deleted_after_runtime_shutdown(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    runtime.run("inspect project")
    runtime.shutdown()

    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_temp_project_can_be_deleted_after_autonomous_failure(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    runtime.run("read missing_file.py")
    runtime.shutdown()

    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_temp_project_can_be_deleted_after_autonomous_success(tmp_path: Path) -> None:
    (tmp_path / "test.py").write_text("print('hello')", encoding="utf-8")
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    res = runtime.run("read test.py")
    assert res.task.state == TaskState.COMPLETED
    runtime.shutdown()

    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_exact_windows_regression_winerror_32(tmp_path: Path) -> None:
    """Exact Windows regression test: reproduces SQLite usage and verifies directory removal with zero WinError 32."""
    db_dir = tmp_path / "data"

    # 1. Create temporary project & database
    settings = Settings(workspace_root=tmp_path, data_dir=db_dir)

    # 2. Create AgentRuntime
    runtime = create_runtime(settings)

    # 3. Execute a task that reads and writes SQLite database
    res = runtime.run("calculate 25 * 4")
    assert res.task.state == TaskState.COMPLETED

    # 4. Use the SQLite database directly
    store = runtime.store
    store.remember("TEST_KEY", "TEST_VALUE")
    assert store.recall("TEST_KEY") == "TEST_VALUE"

    # 5. Shutdown runtime & close all resources
    runtime.shutdown()

    # 6. Delete the temporary directory (MUST succeed without WinError 32)
    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()
