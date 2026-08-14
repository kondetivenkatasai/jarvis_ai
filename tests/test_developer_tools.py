import json
import subprocess
from pathlib import Path

from jarvis.application.factory import create_runtime
from jarvis.config import Settings
from jarvis.domain.models import TaskState
from jarvis.tools.developer import (
    GetRuntimeVersionsTool,
    GitBranchTool,
    GitDiffTool,
    GitLogTool,
    GitStatusTool,
    InspectProjectTool,
    ListJarvisProcessesTool,
    StartDevServerInput,
    StartDevServerTool,
    StopJarvisProcessInput,
    StopJarvisProcessTool,
    WorkingDirInput,
)
from jarvis.tools.terminal import (
    ExecuteCommandInput,
    ExecuteCommandTool,
    ExecutePowerShellInput,
    ExecutePowerShellTool,
)


def test_inspect_project_python(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "test-pkg"\n', encoding="utf-8")
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    tool = InspectProjectTool(settings)

    res = tool.execute(WorkingDirInput(working_directory=str(tmp_path)))
    assert res.success is True
    assert res.data["project_type"] == "python"
    assert res.data["test_framework"] == "pytest"


def test_inspect_project_node_vite(tmp_path: Path) -> None:
    pkg_data = {
        "name": "vite-app",
        "scripts": {"dev": "vite", "build": "vite build", "test": "vitest"},
        "devDependencies": {"vite": "^5.0.0", "vitest": "^1.0.0"},
    }
    (tmp_path / "package.json").write_text(json.dumps(pkg_data), encoding="utf-8")
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    tool = InspectProjectTool(settings)

    res = tool.execute(WorkingDirInput(working_directory=str(tmp_path)))
    assert res.success is True
    assert res.data["project_type"] == "node"
    assert res.data["framework"] == "vite"
    assert res.data["test_framework"] == "vitest"
    assert "build" in res.data["scripts"]


def test_get_runtime_versions() -> None:
    tool = GetRuntimeVersionsTool()
    res = tool.execute({})
    assert res.success is True
    assert "python" in res.data["versions"]
    assert res.data["versions"]["python"] != "not installed"


def test_execute_command_and_powershell(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    cmd_tool = ExecuteCommandTool(settings)
    ps_tool = ExecutePowerShellTool(settings)

    res1 = cmd_tool.execute(ExecuteCommandInput(command="python --version"))
    assert res1.success is True
    assert "Python" in res1.content or "Python" in res1.data["stdout"]

    res2 = ps_tool.execute(ExecutePowerShellInput(command="echo 'Hello PowerShell'"))
    assert res2.success is True
    assert "Hello PowerShell" in res2.content or "Hello PowerShell" in res2.data["stdout"]


def test_process_manager_and_tools(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    start_tool = StartDevServerTool(settings)
    list_tool = ListJarvisProcessesTool()
    stop_tool = StopJarvisProcessTool()

    # Start a dummy python server in background
    start_res = start_tool.execute(StartDevServerInput(working_directory=str(tmp_path), port=8899))
    assert start_res.success is True
    proc_id = start_res.data["process_id"]
    assert proc_id is not None

    # List processes
    list_res = list_tool.execute({})
    assert list_res.success is True
    assert any(p["process_id"] == proc_id for p in list_res.data["processes"])

    # Stop process
    stop_res = stop_tool.execute(StopJarvisProcessInput(process_id=proc_id))
    assert stop_res.success is True
    assert stop_res.data["stopped"] is True


def test_git_inspection_tools(tmp_path: Path) -> None:
    # Initialize a temporary git repository for testing
    subprocess.run(["git", "init"], cwd=tmp_path, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=tmp_path, capture_output=True, check=True)
    subprocess.run(["git", "config", "user.name", "Test User"], cwd=tmp_path, capture_output=True, check=True)
    subprocess.run(["git", "commit", "--allow-empty", "-m", "Initial commit"], cwd=tmp_path, capture_output=True, check=True)
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")

    status_tool = GitStatusTool(settings)
    diff_tool = GitDiffTool(settings)
    log_tool = GitLogTool(settings)
    branch_tool = GitBranchTool(settings)

    assert status_tool.execute(WorkingDirInput()).success is True
    assert diff_tool.execute(WorkingDirInput()).success is True
    assert log_tool.execute(WorkingDirInput()).success is True
    assert branch_tool.execute(WorkingDirInput()).success is True


def test_agent_runtime_developer_commands(tmp_path: Path) -> None:
    subprocess.run(["git", "init"], cwd=tmp_path, capture_output=True, check=True)
    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"))

    try:
        res1 = runtime.run("Check my Python version.")
        assert res1.task.state == TaskState.COMPLETED

        res2 = runtime.run("Inspect my project.")
        assert res2.task.state == TaskState.COMPLETED

        res3 = runtime.run("Show Git status.")
        assert res3.task.state == TaskState.COMPLETED
    finally:
        runtime.store.close()

