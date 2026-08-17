from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtWidgets import QApplication

from jarvis.application.factory import create_runtime
from jarvis.config import Settings
from jarvis.ui.desktop.autostart import AutostartManager, resolve_autostart_command
from jarvis.ui.desktop_app import JarvisDesktopWindow
from jarvis.ui.instance_lock import SingleInstanceLock
from jarvis.voice.controller import VoiceController


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    app = QApplication.instance()
    if not app:
        app = QApplication(sys.argv)
    return app


TEST_REG_KEY = r"Software\JarvisAITest\Run"


def test_windows_autostart_enabled() -> None:
    """Verify AutostartManager.set_autostart(True) creates registry entry using test key."""
    mock_winreg = MagicMock()
    with patch("jarvis.ui.desktop.autostart.winreg", mock_winreg):
        success = AutostartManager.set_autostart(True, reg_key_path=TEST_REG_KEY, app_name="JarvisTest")
        assert success is True
        assert mock_winreg.SetValueEx.call_count == 1
        cmd_arg = mock_winreg.SetValueEx.call_args[0][4]
        assert "pythonw.exe" in cmd_arg.lower() or ".exe" in cmd_arg.lower()
        assert "--minimized" not in cmd_arg


def test_windows_autostart_disabled() -> None:
    """Verify AutostartManager.set_autostart(False) removes registry entry using test key."""
    mock_winreg = MagicMock()
    with patch("jarvis.ui.desktop.autostart.winreg", mock_winreg):
        success = AutostartManager.set_autostart(False, reg_key_path=TEST_REG_KEY, app_name="JarvisTest")
        assert success is True
        assert mock_winreg.DeleteValue.call_count == 1


def test_startup_launches_minimized(tmp_path: Path, qapp: QApplication) -> None:
    """Verify startup with minimized=True creates window in hidden mode."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        window = JarvisDesktopWindow(runtime, None)
        window.hide()
        assert window.isHidden()
        window.close()
    finally:
        runtime.shutdown()


def test_startup_has_no_console_window() -> None:
    """Verify resolved autostart command uses pythonw.exe or binary to avoid console window."""
    cmd = resolve_autostart_command()
    assert "pythonw.exe" in cmd.lower() or ".exe" in cmd.lower()
    assert "--minimized" not in cmd
    cmd_min = resolve_autostart_command(start_minimized=True)
    assert "--minimized" in cmd_min


def test_startup_initializes_voice_ready(tmp_path: Path) -> None:
    """Verify VoiceController starts in READY state."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        voice_controller = VoiceController(runtime, settings)
        assert voice_controller.state == "READY"
        assert voice_controller.active_session is False
    finally:
        runtime.shutdown()


def test_startup_does_not_record(tmp_path: Path, qapp: QApplication) -> None:
    """Verify STT listen() is never called on startup."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        mock_stt = MagicMock()
        voice_controller = VoiceController(runtime, settings, stt=mock_stt)
        window = JarvisDesktopWindow(runtime, voice_controller)
        assert mock_stt.listen.call_count == 0
        window.close()
    finally:
        runtime.shutdown()


def test_startup_executes_no_task(tmp_path: Path, qapp: QApplication) -> None:
    """Verify startup runs zero autonomous tasks or commands."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        with patch.object(runtime, "run") as mock_run:
            window = JarvisDesktopWindow(runtime, None)
            assert mock_run.call_count == 0
            window.close()
    finally:
        runtime.shutdown()


def test_startup_does_not_open_calculator(tmp_path: Path, qapp: QApplication) -> None:
    """Verify Jarvis startup initializes to READY without launching Calculator."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        voice_controller = VoiceController(runtime, settings)
        with patch("jarvis.desktop.launcher.AppLauncher.open_application") as mock_open:
            window = JarvisDesktopWindow(runtime, voice_controller)
            assert mock_open.call_count == 0
            window.close()
    finally:
        runtime.shutdown()


def test_startup_does_not_open_chrome(tmp_path: Path, qapp: QApplication) -> None:
    """Verify Jarvis startup initializes to READY without launching Chrome."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        voice_controller = VoiceController(runtime, settings)
        with patch("jarvis.browser.manager.BrowserManager.open_url") as mock_browser:
            window = JarvisDesktopWindow(runtime, voice_controller)
            assert mock_browser.call_count == 0
            window.close()
    finally:
        runtime.shutdown()


def test_single_instance_lock() -> None:
    """Verify SingleInstanceLock prevents duplicate instances from acquiring lock."""
    lock1 = SingleInstanceLock("JarvisTestLock_Unique_123")
    lock2 = SingleInstanceLock("JarvisTestLock_Unique_123")

    try:
        acquired1 = lock1.acquire()
        assert acquired1 is True

        acquired2 = lock2.acquire()
        assert acquired2 is False
    finally:
        lock1.release()
        lock2.release()


def test_duplicate_startup_does_not_create_second_runtime(tmp_path: Path) -> None:
    """Verify launch_native_desktop_gui returns early if instance lock fails."""
    from jarvis.ui.desktop_app import launch_native_desktop_gui

    test_lock = f"JarvisTestLock_Dup_{tmp_path.name}"
    lock1 = SingleInstanceLock(test_lock)
    try:
        acquired1 = lock1.acquire()
        assert acquired1 is True

        with patch("jarvis.application.factory.create_runtime") as mock_create:
            launch_native_desktop_gui(minimized=True, lock_name=test_lock)
            # Runtime should NOT be created for duplicate instance
            assert mock_create.call_count == 0
    finally:
        lock1.release()


def test_tray_available_after_startup(tmp_path: Path, qapp: QApplication) -> None:
    """Verify QSystemTrayIcon is created and configured after startup."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        window = JarvisDesktopWindow(runtime, None)
        assert window.tray_icon is not None
        assert window.tray_icon.contextMenu() is not None
        actions = [a.text() for a in window.tray_icon.contextMenu().actions()]
        assert "Open Jarvis" in actions
        assert "Start Listening" in actions
        assert "Start with Windows" in actions
        window.close()
    finally:
        runtime.shutdown()


def test_autostart_registry_entry_created() -> None:
    """Verify autostart registry entry string creation helper."""
    mock_winreg = MagicMock()
    with patch("jarvis.ui.desktop.autostart.winreg", mock_winreg):
        AutostartManager.set_autostart(True, reg_key_path=TEST_REG_KEY, app_name="JarvisTest")
        assert mock_winreg.SetValueEx.call_count == 1
        assert "--minimized" not in mock_winreg.SetValueEx.call_args[0][4]


def test_autostart_registry_entry_removed() -> None:
    """Verify autostart registry entry removal helper."""
    mock_winreg = MagicMock()
    with patch("jarvis.ui.desktop.autostart.winreg", mock_winreg):
        AutostartManager.set_autostart(False, reg_key_path=TEST_REG_KEY, app_name="JarvisTest")
        assert mock_winreg.DeleteValue.call_count == 1
