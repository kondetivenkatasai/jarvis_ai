from jarvis.application.factory import create_runtime
from jarvis.config import Settings
from jarvis.domain.models import TaskState


def test_agent_executes_safe_calculation_and_persists_task(tmp_path) -> None:
    with create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")) as runtime:
        result = runtime.run("calculate 9 * 7")
        assert result.task.state == TaskState.COMPLETED
        assert result.task.summary == "63"


def test_agent_handles_tool_error(tmp_path) -> None:
    with create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")) as runtime:
        result = runtime.run("read missing.txt")
        assert result.task.state == TaskState.FAILED
        assert result.tool_results[0].error_code == "not_found"


def test_agent_rejects_unregistered_shell_command(tmp_path) -> None:
    with create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"), requester=lambda _: False) as runtime:
        result = runtime.run("some-command --that-requires-consent")
        assert result.task.state in {TaskState.CANCELLED, TaskState.FAILED}
