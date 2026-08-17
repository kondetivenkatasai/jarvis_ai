from __future__ import annotations

from pathlib import Path

from jarvis.config import Settings
from jarvis.security.confirmation import ConfirmationPath, confirm_action
from jarvis.security.permissions import PermissionLevel, PermissionManager
from jarvis.tools.developer import StartDevServerTool


def test_confirmation_accepts_yes() -> None:
    inputs = ["yes"]
    result = confirm_action("Continue?", input_fn=lambda _: inputs.pop(0))
    assert result is True


def test_confirmation_accepts_y() -> None:
    inputs = ["y"]
    result = confirm_action("Continue?", input_fn=lambda _: inputs.pop(0))
    assert result is True


def test_confirmation_rejects_noisy_input() -> None:
    inputs = ["125*25=", "hello", "y"]
    result = confirm_action("Continue?", input_fn=lambda _: inputs.pop(0))
    assert result is True
    # Verify both noisy inputs were consumed and rejected before accepting 'y'
    assert len(inputs) == 0


def test_confirmation_rejects_unrelated_command() -> None:
    inputs = ["open youtube", "run pytest", "n"]
    result = confirm_action("Continue?", input_fn=lambda _: inputs.pop(0))
    assert result is False
    assert len(inputs) == 0


def test_confirmation_does_not_consume_calculator_input() -> None:
    inputs = ["125*25=", "calculate 42 + 2", "n"]
    result = confirm_action("Continue?", input_fn=lambda _: inputs.pop(0))
    assert result is False
    assert len(inputs) == 0


def test_confirmation_does_not_consume_voice_input() -> None:
    inputs = ["transcription noise 123", "voice input text", "y"]
    result = confirm_action("Continue?", input_fn=lambda _: inputs.pop(0))
    assert result is True
    assert len(inputs) == 0


def test_confirmation_does_not_consume_desktop_input() -> None:
    inputs = ["SendKeys 125*25=", "typewrite hello", "y"]
    result = confirm_action("Continue?", input_fn=lambda _: inputs.pop(0))
    assert result is True
    assert len(inputs) == 0


def test_confirmation_isolated_from_command_buffer() -> None:
    path = ConfirmationPath(input_fn=lambda _: "125*25=")
    # When provided noisy buffer without interactive input stream, returns False safely
    res = path.confirm("Continue?")
    assert res is False


def test_confirmation_after_successful_pytest() -> None:
    inputs = ["125*25=", "y"]
    confirm_path = ConfirmationPath(input_fn=lambda _: inputs.pop(0))
    permissions = PermissionManager(requester=confirm_path.confirm)

    assert permissions.authorize(PermissionLevel.CONFIRMATION_REQUIRED, "run start_dev_server") is True
    assert len(inputs) == 0


def test_confirmation_after_autonomous_planning() -> None:
    inputs = ["random planner text", "n"]
    confirm_path = ConfirmationPath(input_fn=lambda _: inputs.pop(0))
    permissions = PermissionManager(requester=confirm_path.confirm)

    assert permissions.authorize(PermissionLevel.CONFIRMATION_REQUIRED, "run start_dev_server") is False
    assert len(inputs) == 0


def test_confirmation_invalid_input_does_not_execute_tool(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    inputs = ["125*25="]
    confirm_path = ConfirmationPath(input_fn=lambda _: inputs.pop(0))
    permissions = PermissionManager(requester=confirm_path.confirm)

    tool = StartDevServerTool(settings)

    # Permission check with invalid input
    authorized = permissions.authorize(tool.permission_level, f"run {tool.name}")
    assert authorized is False


def test_confirmation_is_idempotent() -> None:
    inputs_1 = ["y"]
    res1 = confirm_action("Continue?", input_fn=lambda _: inputs_1.pop(0))

    inputs_2 = ["y"]
    res2 = confirm_action("Continue?", input_fn=lambda _: inputs_2.pop(0))

    assert res1 is True
    assert res2 is True


def test_scenario_calculator_input_blocks_execution() -> None:
    """Scenario 1: Input '125*25=' -> confirmation rejected, start_dev_server is NOT executed."""
    inputs = ["125*25="]
    confirm_path = ConfirmationPath(input_fn=lambda _: inputs.pop(0))
    permissions = PermissionManager(requester=confirm_path.confirm)

    authorized = permissions.authorize(PermissionLevel.CONFIRMATION_REQUIRED, "run start_dev_server")
    assert authorized is False


def test_scenario_affirmative_executes() -> None:
    """Scenario 2: Input 'y' -> start_dev_server executes."""
    inputs = ["y"]
    confirm_path = ConfirmationPath(input_fn=lambda _: inputs.pop(0))
    permissions = PermissionManager(requester=confirm_path.confirm)

    authorized = permissions.authorize(PermissionLevel.CONFIRMATION_REQUIRED, "run start_dev_server")
    assert authorized is True


def test_scenario_denial_cancels() -> None:
    """Scenario 3: Input 'n' -> task is cancelled safely."""
    inputs = ["n"]
    confirm_path = ConfirmationPath(input_fn=lambda _: inputs.pop(0))
    permissions = PermissionManager(requester=confirm_path.confirm)

    authorized = permissions.authorize(PermissionLevel.CONFIRMATION_REQUIRED, "run start_dev_server")
    assert authorized is False
