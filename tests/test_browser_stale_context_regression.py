from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from playwright._impl._errors import TargetClosedError

from jarvis.application.factory import create_runtime
from jarvis.application.process_manager import ProcessManager
from jarvis.browser.manager import BrowserManager
from jarvis.config import Settings
from jarvis.domain.models import Task, TaskState


@pytest.fixture
def local_html_file(tmp_path: Path) -> Path:
    file_path = tmp_path / "sample.html"
    file_path.write_text("<html><head><title>Stale Test Page</title></head><body><h1>Hello World</h1></body></html>", encoding="utf-8")
    return file_path.resolve()


def test_browser_context_already_closed(tmp_path: Path, local_html_file: Path) -> None:
    """1. Test detection and recovery when browser context was already closed."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    try:
        url = local_html_file.as_uri()
        res1 = manager.open_url(url)
        assert res1["verified"] is True
        assert res1["title"] == "Stale Test Page"

        # Explicitly close the context underlying manager without clearing manager state
        manager._run_safely(lambda: manager._context.close() if manager._context else None)

        # Manager should detect context is closed, invalidate state, recreate context, and succeed
        res2 = manager.open_url(url)
        assert res2["verified"] is True
        assert res2["title"] == "Stale Test Page"
    finally:
        manager.close_browser()


def test_page_already_closed(tmp_path: Path, local_html_file: Path) -> None:
    """2. Test behavior when the active page/tab is closed."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    try:
        url = local_html_file.as_uri()
        manager.open_url(url)
        assert manager._context is not None

        manager._run_safely(lambda: [p.close() for p in (manager._context.pages if manager._context else [])])

        # Context is still alive, but active page closed. ensure_browser creates/returns an alive page.
        res = manager.open_url(url)
        assert res["verified"] is True
        assert res["title"] == "Stale Test Page"
    finally:
        manager.close_browser()


def test_browser_disconnected(tmp_path: Path, local_html_file: Path) -> None:
    """3. Test behavior when underlying browser is disconnected."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    try:
        url = local_html_file.as_uri()
        manager.open_url(url)

        # Force is_connected check to return False to simulate browser process disconnection
        if manager._browser:
            with patch.object(manager._browser, "is_connected", return_value=False):
                assert manager._is_context_alive() is False
                res = manager.open_url(url)
                assert res["verified"] is True
        elif manager._context and hasattr(manager._context, "browser") and manager._context.browser:
            with patch.object(manager._context.browser, "is_connected", return_value=False):
                assert manager._is_context_alive() is False
                res = manager.open_url(url)
                assert res["verified"] is True
    finally:
        manager.close_browser()


def test_browser_recovery_on_target_closed_error(tmp_path: Path, local_html_file: Path) -> None:
    """4. Test automatic 1-time recovery when TargetClosedError is raised during operation."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    try:
        url = local_html_file.as_uri()
        manager.open_url(url)

        attempts = 0
        original_ensure = manager.ensure_browser

        def mock_ensure_with_transient_failure(*args: Any, **kwargs: Any) -> Any:
            nonlocal attempts
            page = original_ensure(*args, **kwargs)
            if attempts == 0:
                attempts += 1
                # Simulate Page.goto raising TargetClosedError on first attempt
                mock_page = MagicMock()
                mock_page.goto.side_effect = TargetClosedError("Target page, context or browser has been closed")
                return mock_page
            return page

        with patch.object(manager, "ensure_browser", side_effect=mock_ensure_with_transient_failure):
            res = manager.open_url(url)
            assert res["verified"] is True
            assert res["title"] == "Stale Test Page"
    finally:
        manager.close_browser()


def test_one_time_retry_limit(tmp_path: Path) -> None:
    """5. Test that recovery attempt maxes out at 1 retry and does not infinite loop."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    try:
        url = "about:blank"
        manager.open_url(url)

        def mock_ensure_always_fails(*args: Any, **kwargs: Any) -> Any:
            mock_page = MagicMock()
            mock_page.goto.side_effect = TargetClosedError("Target page, context or browser has been closed")
            return mock_page

        with patch.object(manager, "ensure_browser", side_effect=mock_ensure_always_fails):
            with pytest.raises(TargetClosedError):
                manager.open_url(url)
    finally:
        manager.close_browser()


def test_failed_recovery_handling(tmp_path: Path, local_html_file: Path) -> None:
    """6. Test clean failure propagation when browser recreation fails."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    try:
        url = local_html_file.as_uri()
        manager.open_url(url)
        manager._run_safely(lambda: manager._context.close() if manager._context else None)

        with patch.object(manager, "ensure_browser", side_effect=RuntimeError("Launch failed")):
            with pytest.raises(RuntimeError, match="Launch failed"):
                manager.open_url(url)
    finally:
        manager.close_browser()


def test_interactive_browser_persistence(tmp_path: Path) -> None:
    """7. Test that close_browser in daemon interactive mode leaves session open unless forced."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=False, browser_persistent=True)
    manager = BrowserManager(settings)

    # In daemon mode without force=True, close_browser returns message indicating session remains open
    with patch.object(manager, "_is_daemon_mode", return_value=True):
        res = manager.close_browser(force=False)
        assert res["browser_open"] is True
        assert res["closed"] is False


def test_test_browser_cleanup_isolation(tmp_path: Path, local_html_file: Path) -> None:
    """8. Test that test mode cleanup does not touch external daemon processes."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    url = local_html_file.as_uri()
    manager.open_url(url)

    # Test mode operates in-process (is_daemon_mode is False)
    assert manager._is_daemon_mode() is False
    res = manager.close_browser()
    assert res["closed"] is True
    assert manager.is_open is False


def test_phase4_timeout_followed_by_browser_operation(tmp_path: Path, local_html_file: Path) -> None:
    """9. Test that Phase 4 task timeout and cleanup allows subsequent browser operations."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    runtime = create_runtime(settings, requester=lambda _: True)

    try:
        url = local_html_file.as_uri()

        # Create task and simulate timeout
        task = Task(command=f"Open {url}.", timeout_seconds=1)
        res_timeout = runtime.orchestrator._handle_task_timeout(task, [])
        assert res_timeout.task.state == TaskState.FAILED

        # Subsequent browser task should run cleanly
        res2 = runtime.run(f"Open {url}.")
        assert res2.task.state == TaskState.COMPLETED
    finally:
        runtime.store.close()


def test_phase4_task_failure_followed_by_browser_operation(tmp_path: Path, local_html_file: Path) -> None:
    """10. Test that Phase 4 task failure and cleanup allows subsequent browser operations."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    runtime = create_runtime(settings, requester=lambda _: True)

    try:
        url = local_html_file.as_uri()

        # Run failing task
        res_fail = runtime.run("Run invalid_nonexistent_command_xyz123.")
        assert res_fail.task.state == TaskState.FAILED

        # Process manager cleanup runs
        ProcessManager().cleanup_all()

        # Subsequent browser operation works
        res2 = runtime.run(f"Open {url}.")
        assert res2.task.state == TaskState.COMPLETED
    finally:
        runtime.store.close()


def test_cross_phase_simulation_stale_browser_recovery(tmp_path: Path, local_html_file: Path) -> None:
    """11. CRITICAL CROSS-PHASE TEST: Simulate Phase 4 task timeout/failure -> cleanup -> stale browser -> recovery."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    runtime = create_runtime(settings, requester=lambda _: True)

    try:
        url = local_html_file.as_uri()

        # Step 1: Execute initial browser operation
        open_res = runtime.run(f"Open {url}.")
        assert open_res.task.state == TaskState.COMPLETED

        # Step 2: Simulate Phase 4 task failure and process cleanup
        failed_task = Task(command="Simulated failing command", timeout_seconds=1)
        runtime.orchestrator._handle_task_timeout(failed_task, [])
        ProcessManager().cleanup_all()

        # Step 3: Simulate browser context getting closed/stale during task failure
        browser_mgr: BrowserManager = runtime.tools.get("open_url").manager
        browser_mgr._run_safely(lambda: browser_mgr._context.close() if browser_mgr._context else None)

        # Step 4: Run new browser request and verify automatic detection, recovery, and success
        nav_res = runtime.run(f"Open {url}.")
        assert nav_res.task.state == TaskState.COMPLETED
        assert "Stale Test Page" in nav_res.tool_results[0].content
    finally:
        runtime.store.close()


def test_pytest_failure_cleanup_followed_by_browser_operation(tmp_path: Path, local_html_file: Path) -> None:
    """12. Test that process/tool task failure and cleanup leaves browser operational for subsequent requests."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    runtime = create_runtime(settings, requester=lambda _: True)

    try:
        url = local_html_file.as_uri()

        # Run failing process command directly (non-recursive)
        runtime.run("execute_command python -c 'import sys; sys.exit(1)'")
        # Process manager cleanup runs
        ProcessManager().cleanup_all()

        # Subsequent browser operation works
        res2 = runtime.run(f"Open {url}.")
        assert res2.task.state == TaskState.COMPLETED
        assert "Stale Test Page" in res2.tool_results[0].content
    finally:
        runtime.store.close()
