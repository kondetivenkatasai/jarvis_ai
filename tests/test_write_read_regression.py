import pytest

from jarvis.application.factory import create_runtime
from jarvis.config import Settings
from jarvis.domain.models import TaskState
from jarvis.models.providers import ModelProviderError, RuleBasedProvider


def test_write_file_and_read_file_registered(tmp_path) -> None:
    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"))
    names = runtime.tools.names()
    assert "write_file" in names
    assert "read_file" in names
    assert "filesystem_write" in names
    assert "filesystem_read" in names


def test_write_file_can_be_selected_executes_and_verifies(tmp_path) -> None:
    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"))
    result = runtime.run('Write print("Hello World") to test.py.')
    assert result.task.state == TaskState.COMPLETED
    assert len(result.tool_results) == 1
    assert result.tool_results[0].success is True
    assert result.tool_results[0].data["verified"] is True
    assert (tmp_path / "test.py").read_text(encoding="utf-8") == 'print("Hello World")'


def test_read_file_returns_content_and_agent_result(tmp_path) -> None:
    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"))
    (tmp_path / "test.py").write_text('print("Hello World")', encoding="utf-8")
    
    result = runtime.run("Read test.py.")
    assert result.task.state == TaskState.COMPLETED
    assert len(result.tool_results) == 1
    assert result.tool_results[0].content == 'print("Hello World")'
    assert result.task.summary == 'print("Hello World")'


def test_unknown_tools_are_rejected() -> None:
    provider = RuleBasedProvider()
    with pytest.raises(ModelProviderError, match="No matching tool rule"):
        provider.create_plan("Do something completely unknown and unsupported", ["read_file"], [])


def test_multistep_execution_phase1(tmp_path) -> None:
    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"))
    result = runtime.run(
        'Create a folder called Phase1Test, create hello.py inside it, write print("Hello from Jarvis") to the file, then read the file and tell me its contents.'
    )
    assert result.task.state == TaskState.COMPLETED
    assert (tmp_path / "Phase1Test").is_dir()
    assert (tmp_path / "Phase1Test" / "hello.py").is_file()
    assert (tmp_path / "Phase1Test" / "hello.py").read_text(encoding="utf-8") == 'print("Hello from Jarvis")'
    assert result.tool_results[-1].content == 'print("Hello from Jarvis")'


@pytest.mark.parametrize(
    "snippet,filename",
    [
        ('print("Hello from Jarvis")', "hello_jarvis.py"),
        ('name = "Jarvis"', "config.py"),
        ('message = \'Hello\'', "msg.py"),
        ('{"name": "Jarvis"}', "data.json"),
        ('const message = "Hello World";', "script.js"),
    ],
)
def test_exact_content_preservation(tmp_path, snippet: str, filename: str) -> None:
    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"))
    result = runtime.run(f"Write {snippet} to {filename}.")
    assert result.task.state == TaskState.COMPLETED
    written = (tmp_path / filename).read_text(encoding="utf-8")
    assert written == snippet
    
    read_result = runtime.run(f"Read {filename}.")
    assert read_result.task.state == TaskState.COMPLETED
    assert read_result.tool_results[0].content == snippet
    assert read_result.task.summary == snippet
