from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

from jarvis.application.factory import create_runtime
from jarvis.application.process_manager import ProcessManager
from jarvis.browser.manager import BrowserManager, _release_profile_locks
from jarvis.config import Settings
from jarvis.domain.models import StepState, TaskState
from jarvis.tools.terminal import ExecuteCommandInput, ExecuteCommandTool


def test_pytest_command_completes_normally(tmp_path: Path) -> None:
    """Verify pytest command completes normally when tests pass."""
    test_dir = tmp_path / "tests"
    test_dir.mkdir(parents=True, exist_ok=True)
    (test_dir / "test_sample.py").write_text("def test_ok(): assert 1 + 1 == 2\n", encoding="utf-8")

    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", command_timeout=30000)
    exec_tool = ExecuteCommandTool(settings)
    res = exec_tool.execute(ExecuteCommandInput(command=f"{sys.executable} -m pytest -q", working_directory=str(tmp_path), timeout=30000))

    assert res.success is True
    assert res.data["exit_code"] == 0
    assert "1 passed" in (res.content + res.data.get("stdout", ""))


def test_pytest_failure_returns_promptly(tmp_path: Path) -> None:
    """Verify pytest command returns promptly with failure exit code when a test fails."""
    test_dir = tmp_path / "tests"
    test_dir.mkdir(parents=True, exist_ok=True)
    (test_dir / "test_sample.py").write_text("def test_fail(): assert 1 == 2\n", encoding="utf-8")

    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", command_timeout=30000)
    exec_tool = ExecuteCommandTool(settings)
    start = time.perf_counter()
    res = exec_tool.execute(ExecuteCommandInput(command=f"{sys.executable} -m pytest -q", working_directory=str(tmp_path), timeout=30000))
    duration = time.perf_counter() - start

    assert duration < 10.0
    assert res.success is False
    assert res.data["exit_code"] != 0
    assert "1 failed" in (res.content + res.data.get("stdout", "") + res.data.get("stderr", ""))


def test_command_timeout_and_process_tree_termination(tmp_path: Path) -> None:
    """Verify command timeout terminates the process tree without leaving orphaned processes."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", command_timeout=1000)
    exec_tool = ExecuteCommandTool(settings)

    cmd = f'{sys.executable} -c "import time; time.sleep(5)"'
    start = time.perf_counter()
    res = exec_tool.execute(ExecuteCommandInput(command=cmd, working_directory=str(tmp_path), timeout=1000))
    duration = time.perf_counter() - start

    assert duration < 5.0
    assert res.success is False
    assert res.error_code == "timeout"
    assert "timed out" in res.content.lower()


def test_stdout_stderr_pipe_consumption_no_deadlock(tmp_path: Path) -> None:
    """Verify large stdout/stderr output does not deadlock subprocess pipe buffers."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", command_timeout=10000)
    exec_tool = ExecuteCommandTool(settings)

    cmd = f'{sys.executable} -c "import sys; print(\'A\'*100000); print(\'B\'*100000, file=sys.stderr)"'
    res = exec_tool.execute(ExecuteCommandInput(command=cmd, working_directory=str(tmp_path), timeout=10000))

    assert res.success is True
    assert len(res.data.get("stdout", "")) > 0
    assert len(res.data.get("stderr", "")) > 0


def test_browser_profile_cleanup_on_success_and_failure(tmp_path: Path) -> None:
    """Verify BrowserManager instances and profile locks are released cleanly without WinError 32."""
    profile_dir = tmp_path / "browser_profile"
    profile_dir.mkdir(parents=True, exist_ok=True)
    settings = Settings(
        workspace_root=tmp_path,
        data_dir=tmp_path / "data",
        browser_headless=True,
        browser_profile=profile_dir,
    )

    manager = BrowserManager(settings)
    assert manager in BrowserManager._instances

    res = manager.cleanup(force=True)
    assert res["closed"] is True
    assert manager not in BrowserManager._instances

    if os.name == "nt":
        _release_profile_locks(profile_dir)

    # Test file write to confirm no lock exists
    test_file = profile_dir / "lock_test.txt"
    test_file.write_text("unlocked", encoding="utf-8")
    assert test_file.read_text(encoding="utf-8") == "unlocked"


def test_autonomous_workflow_cleanup_and_no_orphaned_processes(tmp_path: Path) -> None:
    """Verify autonomous workflow cleans up processes and browser instances on completion/failure."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    runtime = create_runtime(settings)

    try:
        res = runtime.run("Check runtime versions.")
        assert res.task.state == TaskState.COMPLETED
    finally:
        runtime.shutdown()

    pm = ProcessManager()
    active = [p for p in pm.list_processes() if p.get("status") == "running"]
    assert len(active) == 0
    assert len(BrowserManager._instances) == 0


def test_conditional_workflow_skips_devserver_on_pytest_failure(tmp_path: Path) -> None:
    """Verify that if tests fail or time out, start_dev_server is skipped and does NOT execute."""
    pkg_data = {
        "name": "mock-failing-app",
        "scripts": {"dev": "python -m http.server 8000"},
    }
    (tmp_path / "package.json").write_text(json.dumps(pkg_data), encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "mock-app"\n', encoding="utf-8")
    test_dir = tmp_path / "tests"
    test_dir.mkdir(parents=True, exist_ok=True)
    (test_dir / "test_fail.py").write_text("def test_failing(): assert False\n", encoding="utf-8")

    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    runtime = create_runtime(settings, requester=lambda _: True)

    try:
        res = runtime.run("Inspect my Jarvis project, run the tests, and if they pass start the development server and open it in Chrome.")

        assert res.task.state == TaskState.FAILED
        assert res.task.plan is not None

        # Check step states: run_tests failed, start_dev_server skipped
        test_step = next((s for s in res.task.plan.steps if s.tool_name == "run_tests"), None)
        dev_step = next((s for s in res.task.plan.steps if s.tool_name == "start_dev_server"), None)

        assert test_step is not None and test_step.state == StepState.FAILED
        if dev_step:
            assert dev_step.state in {StepState.SKIPPED, StepState.PENDING}

        # Verify process manager has no running dev server
        pm = ProcessManager()
        running_servers = [p for p in pm.list_processes() if "http.server" in p.get("command", "") and p.get("status") == "running"]
        assert len(running_servers) == 0
    finally:
        runtime.shutdown()
