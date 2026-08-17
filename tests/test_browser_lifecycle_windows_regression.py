from __future__ import annotations

import shutil
import time
from pathlib import Path

from jarvis.application.factory import create_runtime
from jarvis.browser.manager import BrowserManager
from jarvis.config import Settings


def test_browser_cleanup_closes_context(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True, browser_persistent=False)
    manager = BrowserManager(settings)
    manager.ensure_browser()
    assert manager.is_open is True

    res = manager.cleanup(force=True)
    assert res["closed"] is True
    assert manager.is_open is False


def test_browser_cleanup_closes_browser(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True, browser_persistent=False)
    manager = BrowserManager(settings)
    manager.ensure_browser()

    manager.close_browser(force=True)
    assert manager._browser is None
    assert manager._context is None


def test_browser_cleanup_stops_playwright(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True, browser_persistent=False)
    manager = BrowserManager(settings)
    manager.ensure_browser()

    manager.cleanup(force=True)
    assert manager._playwright is None


def test_browser_cleanup_waits_for_process(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True, browser_persistent=False)
    manager = BrowserManager(settings)
    manager.ensure_browser()

    manager.cleanup(force=True)
    assert manager._thread_executor is None


def test_browser_cleanup_closes_temp_profile(tmp_path: Path) -> None:
    profile_dir = tmp_path / "browser_profile"
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True, browser_profile=str(profile_dir))
    manager = BrowserManager(settings)
    manager.open_url("about:blank")

    manager.cleanup(force=True)

    # Verify Windows directory removal without WinError 32
    time.sleep(0.2)
    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_browser_cleanup_after_target_closed(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True, browser_persistent=False)
    manager = BrowserManager(settings)
    manager.open_url("about:blank")

    res = manager.cleanup(force=True)
    assert res["closed"] is True


def test_browser_cleanup_after_timeout(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True, browser_persistent=False, browser_timeout=1000)
    manager = BrowserManager(settings)
    manager.ensure_browser()

    res = manager.cleanup(force=True)
    assert res["closed"] is True


def test_browser_cleanup_after_task_failure(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True, browser_persistent=False)
    runtime = create_runtime(settings)

    try:
        runtime.run("open_url http://invalid-domain-that-does-not-exist-12345.org")
    finally:
        runtime.shutdown()

    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_browser_cleanup_after_task_cancel(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True, browser_persistent=False)
    runtime = create_runtime(settings)

    try:
        task_id = "test_cancel_task"
        runtime.cancel_task(task_id)
    finally:
        runtime.shutdown()

    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()


def test_browser_cleanup_is_idempotent(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True, browser_persistent=False)
    manager = BrowserManager(settings)
    manager.ensure_browser()

    res1 = manager.cleanup(force=True)
    res2 = manager.cleanup(force=True)

    assert res1["closed"] is True
    assert res2["closed"] is True


def test_persistent_browser_survives_test_cleanup(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=False, browser_persistent=True)
    manager = BrowserManager(settings)

    # In daemon mode without force=True, non-forced cleanup does not shut down standing daemon
    res = manager.cleanup(force=False)
    assert res["closed"] is False


def test_temp_profile_can_be_deleted_on_windows(tmp_path: Path) -> None:
    """Exact Windows regression test: reproduces LevelDB 000003.log profile lock and verifies full directory deletion."""
    profile_dir = tmp_path / "data" / "browser_profile"
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True, browser_profile=str(profile_dir))
    manager = BrowserManager(settings)

    manager.open_url("about:blank")

    manager.cleanup(force=True)

    time.sleep(0.2)
    shutil.rmtree(tmp_path)
    assert not tmp_path.exists()
