from unittest.mock import patch

from jarvis.application.factory import create_runtime
from jarvis.config import Settings
from jarvis.domain.models import PermissionLevel, TaskState
from jarvis.security.permissions import PermissionManager, classify_terminal_command
from jarvis.ui.cli import _confirm


def test_permissions_and_terminal_classification() -> None:
    assert PermissionManager().authorize(PermissionLevel.SAFE, "read")
    assert not PermissionManager().authorize(PermissionLevel.CONFIRMATION_REQUIRED, "write")
    assert PermissionManager(lambda _: True).authorize(PermissionLevel.DANGEROUS, "delete")
    assert classify_terminal_command("dir") == PermissionLevel.SAFE
    assert classify_terminal_command("Remove-Item demo.txt") == PermissionLevel.DANGEROUS


def test_confirm_yes_and_no() -> None:
    with patch("builtins.input", side_effect=["y"]):
        assert _confirm("Prompt: ") is True
    with patch("builtins.input", side_effect=["yes"]):
        assert _confirm("Prompt: ") is True
    with patch("builtins.input", side_effect=["n"]):
        assert _confirm("Prompt: ") is False
    with patch("builtins.input", side_effect=["no"]):
        assert _confirm("Prompt: ") is False


def test_confirm_eof_and_keyboard_interrupt() -> None:
    with patch("builtins.input", side_effect=EOFError):
        assert _confirm("Prompt: ") is False

    with patch("builtins.input", side_effect=KeyboardInterrupt):
        assert _confirm("Prompt: ") is False


def test_permission_manager_eof_and_keyboard_interrupt() -> None:
    pm_eof = PermissionManager(lambda msg: (_ for _ in ()).throw(EOFError))
    assert pm_eof.authorize(PermissionLevel.CONFIRMATION_REQUIRED, "test_action") is False

    pm_ki = PermissionManager(lambda msg: (_ for _ in ()).throw(KeyboardInterrupt))
    assert pm_ki.authorize(PermissionLevel.CONFIRMATION_REQUIRED, "test_action") is False


def test_start_dev_server_permission_flow_accepted(tmp_path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings, requester=lambda msg: True)
    try:
        res = runtime.run("start dev server")
        assert res.task.state == TaskState.COMPLETED
        assert "Development server started" in res.task.summary or "Started" in res.task.summary
    finally:
        runtime.store.close()


def test_start_dev_server_permission_flow_denied(tmp_path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings, requester=lambda msg: False)
    try:
        res = runtime.run("start dev server")
        assert res.task.state == TaskState.CANCELLED
        assert "permission" in res.task.summary.lower() and "denied" in res.task.summary.lower()
    finally:
        runtime.store.close()
