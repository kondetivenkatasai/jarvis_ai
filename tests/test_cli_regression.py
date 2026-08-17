from __future__ import annotations

import sys
from unittest.mock import MagicMock, patch

import pytest

from jarvis.models.providers import RuleBasedProvider
from jarvis.ui.cli import main


def test_cli_default_verbose_false(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify CLI parses arguments with default verbose=False."""
    monkeypatch.setattr(sys, "argv", ["jarvis", "open youtube"])
    with patch("jarvis.ui.cli.configure_logging") as mock_log, patch("jarvis.ui.cli.create_runtime") as mock_runtime:
        mock_rt = MagicMock()
        mock_runtime.return_value = mock_rt
        main()
        mock_log.assert_called_once_with(False)


def test_cli_verbose_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify CLI parses --verbose flag correctly."""
    monkeypatch.setattr(sys, "argv", ["jarvis", "--verbose", "open youtube"])
    with patch("jarvis.ui.cli.configure_logging") as mock_log, patch("jarvis.ui.cli.create_runtime") as mock_runtime:
        mock_rt = MagicMock()
        mock_runtime.return_value = mock_rt
        main()
        mock_log.assert_called_once_with(True)


def test_cli_normal_command_does_not_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify jarvis 'open youtube' runs through main without AttributeError."""
    monkeypatch.setattr(sys, "argv", ["jarvis", "open youtube"])
    with patch("jarvis.ui.cli.configure_logging") as mock_log, patch("jarvis.ui.cli.create_runtime") as mock_runtime:
        mock_rt = MagicMock()
        mock_runtime.return_value = mock_rt
        main()
        assert mock_log.call_count == 1
        assert mock_rt.run.call_count == 1
        mock_rt.run.assert_called_once_with("open youtube")


def test_cli_gui_mode_does_not_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify jarvis --gui launches desktop GUI without AttributeError."""
    monkeypatch.setattr(sys, "argv", ["jarvis", "--gui"])
    with patch("jarvis.ui.cli.configure_logging") as mock_log, patch("jarvis.ui.gui.launch_desktop_gui") as mock_gui:
        main()
        assert mock_log.call_count == 1
        mock_log.assert_called_once_with(False)
        assert mock_gui.call_count == 1


def test_cli_startup_mode_does_not_crash(monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify jarvis without command or flags enters interactive mode or exits cleanly."""
    monkeypatch.setattr(sys, "argv", ["jarvis"])
    with patch("jarvis.ui.cli.configure_logging") as mock_log, \
         patch("jarvis.ui.cli.create_runtime") as mock_runtime, \
         patch("builtins.input", side_effect=KeyboardInterrupt):
        mock_rt = MagicMock()
        mock_runtime.return_value = mock_rt
        main()
        assert mock_log.call_count == 1
        mock_log.assert_called_once_with(False)


def test_open_youtube_planner_routing() -> None:
    """Verify 'open youtube' command routes to open_url browser tool with youtube URL when no desktop app is registered."""
    from unittest.mock import MagicMock

    from jarvis.desktop.app_registry import AppRegistry
    mock_reg = MagicMock(spec=AppRegistry)
    mock_reg.resolve_application.return_value = None
    planner = RuleBasedProvider(app_registry=mock_reg)
    plan = planner.create_plan("open youtube", available_tools=["open_url", "read_page", "open_application"], context=[])
    steps = plan.steps

    assert len(steps) >= 1
    assert steps[0].tool_name == "open_url"
    assert "youtube.com" in steps[0].arguments.get("url", "").lower()
