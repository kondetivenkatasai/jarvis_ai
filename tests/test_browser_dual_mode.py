import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from jarvis.browser.manager import BrowserManager, _is_cdp_reachable
from jarvis.config import Settings


def test_default_browser_mode_is_isolated(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    assert settings.browser_mode == "isolated"
    assert settings.browser_cdp_url == "http://127.0.0.1:9222"
    assert settings.browser_attach_fallback is False


def test_isolated_browser_launch_and_operations(tmp_path: Path) -> None:
    settings = Settings(
        workspace_root=tmp_path,
        data_dir=tmp_path / "data",
        browser_mode="isolated",
        browser_headless=True,
    )
    manager = BrowserManager(settings)
    try:
        page = manager.ensure_browser()
        assert page is not None
        state = manager.get_state()
        assert state["browser_open"] is True
        assert state["mode"] == "isolated"

        # Verify page title and url operations
        title = manager.get_page_title()
        assert isinstance(title, str)

        url = manager.get_current_url()
        assert isinstance(url, str)
    finally:
        manager.close_browser()


def test_cdp_reachability_check_unreachable() -> None:
    assert _is_cdp_reachable("http://127.0.0.1:59999") is False


def test_attach_mode_unreachable_without_fallback_raises_error(tmp_path: Path) -> None:
    settings = Settings(
        workspace_root=tmp_path,
        data_dir=tmp_path / "data",
        browser_mode="attach",
        browser_cdp_url="http://127.0.0.1:59999",
        browser_attach_fallback=False,
    )
    manager = BrowserManager(settings)
    with pytest.raises(RuntimeError, match="Could not connect to Chrome at http://127.0.0.1:59999"):
        manager.ensure_browser()


def test_attach_mode_unreachable_with_fallback_launches_isolated(tmp_path: Path) -> None:
    settings = Settings(
        workspace_root=tmp_path,
        data_dir=tmp_path / "data",
        browser_mode="attach",
        browser_cdp_url="http://127.0.0.1:59999",
        browser_attach_fallback=True,
        browser_headless=True,
    )
    manager = BrowserManager(settings)
    try:
        page = manager.ensure_browser()
        assert page is not None
        assert manager.is_open is True
    finally:
        manager.close_browser()


@patch("jarvis.browser.manager._is_cdp_reachable", return_value=True)
def test_attach_mode_connects_over_cdp(mock_reachable: MagicMock, tmp_path: Path) -> None:
    settings = Settings(
        workspace_root=tmp_path,
        data_dir=tmp_path / "data",
        browser_mode="attach",
        browser_cdp_url="http://127.0.0.1:9222",
        browser_attach_fallback=False,
    )
    manager = BrowserManager(settings)

    mock_playwright = MagicMock()
    mock_chromium = MagicMock()
    mock_browser = MagicMock()
    mock_context = MagicMock()
    mock_page = MagicMock()

    mock_playwright.chromium = mock_chromium
    mock_chromium.connect_over_cdp.return_value = mock_browser
    mock_browser.contexts = [mock_context]
    mock_context.pages = [mock_page]
    mock_page.is_closed.return_value = False

    with patch("jarvis.browser.manager.sync_playwright") as mock_sync_pw:
        mock_sync_pw.return_value.start.return_value = mock_playwright
        page = manager.ensure_browser()

        assert page == mock_page
        mock_chromium.connect_over_cdp.assert_called_once_with("http://127.0.0.1:9222")


@patch("jarvis.browser.manager._is_cdp_reachable", return_value=False)
def test_attach_mode_stale_recovery_fails_predictably_on_disconnect(mock_reachable: MagicMock, tmp_path: Path) -> None:
    settings = Settings(
        workspace_root=tmp_path,
        data_dir=tmp_path / "data",
        browser_mode="attach",
        browser_cdp_url="http://127.0.0.1:9222",
        browser_attach_fallback=False,
    )
    manager = BrowserManager(settings)

    def failing_fn() -> None:
        from playwright._impl._errors import TargetClosedError
        raise TargetClosedError("Target page, context or browser has been closed")

    with pytest.raises(RuntimeError, match="Existing Chrome is no longer available."):
        manager._with_recovery(failing_fn)


def test_attach_mode_safety_does_not_touch_user_data(tmp_path: Path) -> None:
    # Verify profile directory for isolated mode is separated from user data
    settings = Settings(
        workspace_root=tmp_path,
        data_dir=tmp_path / "data",
        browser_mode="attach",
        browser_cdp_url="http://127.0.0.1:9222",
    )

    chrome_user_data = Path(os.path.expanduser("~")) / "AppData" / "Local" / "Google" / "Chrome" / "User Data"
    assert settings.resolved_browser_profile != chrome_user_data


def test_mode_switching_invalidates_previous_context(tmp_path: Path) -> None:
    settings = Settings(
        workspace_root=tmp_path,
        data_dir=tmp_path / "data",
        browser_mode="isolated",
        browser_headless=True,
    )
    manager = BrowserManager(settings)
    try:
        manager.ensure_browser()
        assert manager._active_mode == "isolated"

        # Switch mode to attach with unreachable CDP
        settings.browser_mode = "attach"
        settings.browser_cdp_url = "http://127.0.0.1:59999"
        settings.browser_attach_fallback = False

        with pytest.raises(RuntimeError, match="Could not connect to Chrome"):
            manager.ensure_browser()

        # Verify old context was closed/invalidated during mode switch
        assert manager._active_mode is None
        assert manager._context is None
    finally:
        manager.close_browser()


@patch("jarvis.browser.manager._find_chrome_executable", return_value="C:\\Fake\\chrome.exe")
@patch("jarvis.browser.manager.subprocess.Popen")
@patch("jarvis.browser.manager._is_cdp_reachable")
def test_managed_mode_launches_chrome_when_unreachable(
    mock_cdp_reachable: MagicMock,
    mock_popen: MagicMock,
    mock_find_chrome: MagicMock,
    tmp_path: Path,
) -> None:
    mock_cdp_reachable.side_effect = [False, True, True]

    settings = Settings(
        workspace_root=tmp_path,
        data_dir=tmp_path / "data",
        browser_mode="managed",
        browser_cdp_url="http://127.0.0.1:9222",
    )
    manager = BrowserManager(settings)

    mock_playwright = MagicMock()
    mock_chromium = MagicMock()
    mock_browser = MagicMock()
    mock_context = MagicMock()
    mock_page = MagicMock()

    mock_playwright.chromium = mock_chromium
    mock_chromium.connect_over_cdp.return_value = mock_browser
    mock_browser.contexts = [mock_context]
    mock_context.pages = [mock_page]
    mock_page.is_closed.return_value = False

    with patch("jarvis.browser.manager.sync_playwright") as mock_sync_pw:
        mock_sync_pw.return_value.start.return_value = mock_playwright
        page = manager.ensure_browser()

        assert page == mock_page
        mock_popen.assert_called_once()
        mock_chromium.connect_over_cdp.assert_called_once_with("http://127.0.0.1:9222")


@patch("jarvis.browser.manager.subprocess.Popen")
@patch("jarvis.browser.manager._is_cdp_reachable", return_value=True)
def test_managed_mode_reuses_existing_chrome_without_relaunch(
    mock_cdp_reachable: MagicMock,
    mock_popen: MagicMock,
    tmp_path: Path,
) -> None:
    settings = Settings(
        workspace_root=tmp_path,
        data_dir=tmp_path / "data",
        browser_mode="managed",
        browser_cdp_url="http://127.0.0.1:9222",
    )
    manager = BrowserManager(settings)

    mock_playwright = MagicMock()
    mock_chromium = MagicMock()
    mock_browser = MagicMock()
    mock_context = MagicMock()
    mock_page = MagicMock()

    mock_playwright.chromium = mock_chromium
    mock_chromium.connect_over_cdp.return_value = mock_browser
    mock_browser.contexts = [mock_context]
    mock_context.pages = [mock_page]
    mock_page.is_closed.return_value = False

    with patch("jarvis.browser.manager.sync_playwright") as mock_sync_pw:
        mock_sync_pw.return_value.start.return_value = mock_playwright
        page = manager.ensure_browser()

        assert page == mock_page
        mock_popen.assert_not_called()
        mock_chromium.connect_over_cdp.assert_called_once_with("http://127.0.0.1:9222")


@patch("jarvis.browser.manager._find_chrome_executable", return_value="C:\\Fake\\chrome.exe")
@patch("jarvis.browser.manager.subprocess.Popen")
@patch("jarvis.browser.manager._is_cdp_reachable", return_value=False)
def test_managed_mode_failed_startup_timeout(
    mock_cdp_reachable: MagicMock,
    mock_popen: MagicMock,
    mock_find_chrome: MagicMock,
    tmp_path: Path,
) -> None:
    settings = Settings(
        workspace_root=tmp_path,
        data_dir=tmp_path / "data",
        browser_mode="managed",
        browser_cdp_url="http://127.0.0.1:9222",
    )
    manager = BrowserManager(settings)

    with pytest.raises(RuntimeError, match="Managed Chrome process failed to start CDP endpoint"):
        manager.ensure_browser()
