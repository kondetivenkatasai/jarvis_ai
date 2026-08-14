from pathlib import Path

from jarvis.config import Settings
from jarvis.domain.models import PermissionLevel
from jarvis.security.command_validator import CommandValidator
from jarvis.security.permissions import PermissionManager
from jarvis.tools.terminal import ExecuteCommandInput, ExecuteCommandTool


def test_command_validator_classification() -> None:
    # READ_ONLY
    assert CommandValidator.classify("python --version") == PermissionLevel.READ_ONLY
    assert CommandValidator.classify("node --version") == PermissionLevel.READ_ONLY
    assert CommandValidator.classify("git status") == PermissionLevel.READ_ONLY
    assert CommandValidator.classify("dir") == PermissionLevel.SAFE


    # SAFE
    assert CommandValidator.classify("pytest") == PermissionLevel.SAFE
    assert CommandValidator.classify("npm test") == PermissionLevel.SAFE
    assert CommandValidator.classify("git diff") == PermissionLevel.SAFE

    # CONFIRM
    assert CommandValidator.classify("npm install") == PermissionLevel.CONFIRMATION_REQUIRED
    assert CommandValidator.classify("pip install requests") == PermissionLevel.CONFIRMATION_REQUIRED
    assert CommandValidator.classify("git push origin main") == PermissionLevel.CONFIRMATION_REQUIRED
    assert CommandValidator.classify("git checkout feature") == PermissionLevel.CONFIRMATION_REQUIRED

    # HIGH_RISK
    assert CommandValidator.classify("Remove-Item important.txt") == PermissionLevel.HIGH_RISK
    assert CommandValidator.classify("del /f /q secret.txt") == PermissionLevel.HIGH_RISK
    assert CommandValidator.classify("shutdown /s") == PermissionLevel.HIGH_RISK

    # BLOCKED
    assert CommandValidator.classify("Set-MpPreference -DisableRealtimeMonitoring $true") == PermissionLevel.BLOCKED
    assert CommandValidator.classify("powershell -EncodedCommand JABh") == PermissionLevel.BLOCKED


def test_command_chaining_security_elevation() -> None:
    # Chaining safe prefix with high risk command must yield HIGH_RISK
    chained = "echo hello && Remove-Item important.txt"
    assert CommandValidator.classify(chained) == PermissionLevel.HIGH_RISK

    # Pipeline with blocked command must yield BLOCKED
    piped = "dir | Set-MpPreference"
    assert CommandValidator.classify(piped) == PermissionLevel.BLOCKED


def test_permissions_manager_authorization() -> None:
    pm = PermissionManager(requester=lambda _: True)
    assert pm.authorize(PermissionLevel.READ_ONLY, "test") is True
    assert pm.authorize(PermissionLevel.SAFE, "test") is True
    assert pm.authorize(PermissionLevel.BLOCKED, "test") is False

    pm_no_prompt = PermissionManager(requester=None)
    assert pm_no_prompt.authorize(PermissionLevel.CONFIRMATION_REQUIRED, "test") is False
    assert pm_no_prompt.authorize(PermissionLevel.HIGH_RISK, "test") is False


def test_execute_command_working_directory_validation(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    tool = ExecuteCommandTool(settings)

    # Valid working dir
    sub_dir = tmp_path / "sub"
    sub_dir.mkdir()
    res = tool.execute(ExecuteCommandInput(command="python --version", working_directory=str(sub_dir)))
    assert res.success is True
    assert res.data["working_directory"] == str(sub_dir.resolve())

    # Invalid working dir
    non_existent = tmp_path / "non_existent_folder_xyz"
    res_err = tool.execute(ExecuteCommandInput(command="python --version", working_directory=str(non_existent)))
    assert res_err.success is False
    assert res_err.error_code == "invalid_directory"


def test_subprocess_stdin_non_blocking_and_pipes(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    tool = ExecuteCommandTool(settings)

    # Command that attempts to read stdin should fail/terminate cleanly due to DEVNULL rather than hanging
    res = tool.execute(ExecuteCommandInput(command='python -c "import sys; print(sys.stdin.read())"'))
    assert res.success is True
    assert res.data["stdout"].strip() == ""


def test_subprocess_timeout_cleanup(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    tool = ExecuteCommandTool(settings)

    # Test explicit timeout (1 second timeout for 5 second sleep)
    res = tool.execute(ExecuteCommandInput(command='python -c "import time; time.sleep(5)"', timeout=1000))
    assert res.success is False
    assert res.error_code == "timeout"
    assert "timed out" in res.content
