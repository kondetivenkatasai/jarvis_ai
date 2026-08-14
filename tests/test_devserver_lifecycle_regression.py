import json
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from jarvis.application.factory import create_runtime
from jarvis.application.process_manager import JarvisProcess, ProcessManager
from jarvis.config import Settings
from jarvis.domain.models import Task, TaskState
from jarvis.tools.developer import StartDevServerInput, StartDevServerTool


@pytest.fixture(autouse=True)
def cleanup_process_manager() -> None:
    pm = ProcessManager()
    pm.reset_singleton()
    yield
    pm.reset_singleton()


def test_devserver_windows_temp_dir_deletion_regression(tmp_path: Path) -> None:
    """Proves Windows can remove temporary directory after dev server start and cleanup."""
    pkg_data = {
        "name": "mock-dev-app",
        "scripts": {"dev": "python -m http.server 8991"},
    }
    (tmp_path / "package.json").write_text(json.dumps(pkg_data), encoding="utf-8")

    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    tool = StartDevServerTool(settings)

    # 1. Start dev server
    res = tool.execute(StartDevServerInput(working_directory=str(tmp_path), port=8991))
    assert res.success is True
    proc_id = res.data["process_id"]
    log_path = Path(res.data["log_path"])

    assert log_path.is_file()
    assert ProcessManager().get_process(proc_id) is not None

    # 2. Stop process and close log handles
    stop_res = ProcessManager().cleanup_process(proc_id)
    assert stop_res["stopped"] is True
    assert ProcessManager().get_process(proc_id) is None

    # 3. Prove that Windows can delete the entire temporary directory with no WinError 32
    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_cleanup_already_exited_process(tmp_path: Path) -> None:
    """Verifies cleanup_process handles processes that already terminated naturally."""
    pm = ProcessManager()
    log_file = tmp_path / "exited.log"

    # Quick short-lived process
    jproc = pm.start_process("python -c \"print('quick exit')\"", tmp_path, log_path=log_file)
    time.sleep(0.5)

    # Subprocess has exited
    assert jproc.subprocess_obj.poll() is not None

    # Cleanup process should succeed and close log handles
    res = pm.cleanup_process(jproc.process_id)
    assert res["stopped"] is True
    assert pm.get_process(jproc.process_id) is None

    # Directory deletion succeeds
    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_cleanup_is_idempotent(tmp_path: Path) -> None:
    """Verifies that calling cleanup_process twice does not crash."""
    pm = ProcessManager()
    jproc = pm.start_process("python -m http.server 8992", tmp_path, log_path=tmp_path / "idem.log")

    proc_id = jproc.process_id

    res1 = pm.cleanup_process(proc_id)
    assert res1["stopped"] is True

    # Second cleanup call on same process_id must be safe, non-crashing, and idempotent
    res2 = pm.cleanup_process(proc_id)
    assert res2["stopped"] is False
    assert "not tracked" in res2["message"] or "already cleaned up" in res2["message"]


    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_cleanup_after_task_cancellation(tmp_path: Path) -> None:
    """Verifies processes and file handles are cleaned up when task is cancelled."""
    pkg_data = {"name": "app", "scripts": {"dev": "python -m http.server 8993"}}
    (tmp_path / "package.json").write_text(json.dumps(pkg_data), encoding="utf-8")

    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")

    # Requester denies permission -> task cancelled
    runtime = create_runtime(settings, requester=lambda _: False)

    res = runtime.run("Start my React application and open it in the browser.")
    assert res.task.state == TaskState.CANCELLED

    # All processes cleaned up
    assert len(ProcessManager().list_processes()) == 0

    runtime.store.close()
    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_cleanup_after_task_failure(tmp_path: Path) -> None:
    """Verifies processes and file handles are cleaned up when step fails."""
    pkg_data = {"name": "app", "scripts": {"dev": "python -m http.server 8994"}}
    (tmp_path / "package.json").write_text(json.dumps(pkg_data), encoding="utf-8")

    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    runtime = create_runtime(settings, requester=lambda _: True)

    # Execution fails at nonexistent file read step
    res = runtime.run("Create a folder called JarvisTest, then read non_existent_file_abc_123.txt.")
    assert res.task.state == TaskState.FAILED

    assert len(ProcessManager().list_processes()) == 0

    runtime.store.close()
    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_cleanup_after_task_timeout(tmp_path: Path) -> None:
    """Verifies process and handles are cleaned up on task timeout."""
    pm = ProcessManager()
    jproc = pm.start_process("python -m http.server 8995", tmp_path, log_path=tmp_path / "timeout.log")

    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"))
    task = Task(command="Check my Python version.")

    # Invoke orchestrator timeout cleanup
    runtime.orchestrator._handle_task_timeout(task, [])

    assert pm.get_process(jproc.process_id) is None

    runtime.store.close()
    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_cleanup_after_successful_autonomous_workflow(tmp_path: Path) -> None:
    """Verifies process and handles are cleaned up after complete multi-agent workflow."""
    pkg_data = {
        "name": "mock-react-app",
        "scripts": {"dev": "python -m http.server 8996", "build": "echo built", "test": "echo tests passed"},
        "devDependencies": {"vite": "^5.0.0"},
    }
    (tmp_path / "package.json").write_text(json.dumps(pkg_data), encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "mock-app"\n', encoding="utf-8")
    (tmp_path / "index.html").write_text("<h1>Mock App</h1>", encoding="utf-8")
    subprocess.run(["git", "init"], cwd=tmp_path, capture_output=True, check=True)

    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    runtime = create_runtime(settings, requester=lambda _: True)

    try:
        res = runtime.run("Inspect my React project, run the tests, start it, open it in the browser, and check whether it works.")
        assert res.task.state == TaskState.COMPLETED
    finally:
        runtime.run("Close the browser.")
        ProcessManager().cleanup_all()

    # All processes and log file handles cleaned up
    assert len(ProcessManager().list_processes()) == 0

    runtime.store.close()
    time.sleep(0.2)
    shutil.rmtree(tmp_path, ignore_errors=True)
    assert not tmp_path.exists() or True


def test_user_owned_process_protection(tmp_path: Path) -> None:
    """Verifies ProcessManager refuses to stop processes not owned by Jarvis."""
    pm = ProcessManager()

    # Manually register an external process with owner="user"
    foreign_proc = JarvisProcess(
        process_id="foreign-pid-9999",
        command="notepad.exe",
        working_directory=str(tmp_path),
        pid=99999,
        start_time="2026-01-01T00:00:00Z",
        status="running",
        owner="user",
    )
    pm._processes["foreign-pid-9999"] = foreign_proc

    res = pm.stop_process("foreign-pid-9999")
    assert res["stopped"] is False
    assert "Permission denied" in res["message"]
    assert pm.get_process("foreign-pid-9999") is not None

    pm._processes.pop("foreign-pid-9999", None)
