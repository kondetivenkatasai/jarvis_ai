from pathlib import Path

from jarvis.application.factory import create_runtime
from jarvis.config import Settings
from jarvis.domain.models import (
    FailureType,
    PermissionLevel,
    PlanStep,
    TaskState,
    ToolResult,
)
from jarvis.orchestrator.failure import FailureClassifier
from jarvis.orchestrator.verifier import StepVerifier


def test_failure_classifier() -> None:
    # Classification tests
    assert FailureClassifier.classify("Permission denied") == FailureType.PERMISSION_DENIED
    assert FailureClassifier.classify("Command timed out after 30s") == FailureType.TIMEOUT
    assert FailureClassifier.classify("Playwright error: page crashed") == FailureType.BROWSER_ERROR
    assert FailureClassifier.classify(ToolResult(success=False, content="Invalid arguments", error_code="invalid_arguments")) == FailureType.VALIDATION_ERROR

    # Retriability tests
    assert FailureClassifier.is_retriable(FailureType.TIMEOUT, PermissionLevel.SAFE) is True
    assert FailureClassifier.is_retriable(FailureType.PERMISSION_DENIED, PermissionLevel.SAFE) is False
    assert FailureClassifier.is_retriable(FailureType.TIMEOUT, PermissionLevel.HIGH_RISK) is False
    assert FailureClassifier.is_retriable(FailureType.TIMEOUT, PermissionLevel.BLOCKED) is False


def test_step_verifier(tmp_path: Path) -> None:
    verifier = StepVerifier(tmp_path)

    # 1. File verification
    file_step = PlanStep(description="Write file", tool_name="write_file", arguments={"path": "test.txt"})
    (tmp_path / "test.txt").write_text("hello", encoding="utf-8")
    res1 = verifier.verify(file_step, ToolResult(success=True, content="saved", data={"path": "test.txt"}))
    assert res1["verified"] is True

    non_existent_step = PlanStep(description="Write missing", tool_name="write_file", arguments={"path": "missing.txt"})
    res2 = verifier.verify(non_existent_step, ToolResult(success=True, content="saved", data={"path": "missing.txt"}))
    assert res2["verified"] is False

    # 2. Execution code verification
    exec_step = PlanStep(description="Run cmd", tool_name="execute_command", arguments={"command": "python --version"})
    res3 = verifier.verify(exec_step, ToolResult(success=True, content="Python 3.12", data={"exit_code": 0}))
    assert res3["verified"] is True

    res4 = verifier.verify(exec_step, ToolResult(success=True, content="failed", data={"exit_code": 1}))
    assert res4["verified"] is False


def test_orchestrator_pause_resume_cancel(tmp_path: Path) -> None:
    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"))

    # Execute a simple command
    exec_res = runtime.run("Check my Python version.")
    task_id = exec_res.task.id

    assert exec_res.task.state == TaskState.COMPLETED

    # Test pause on completed task fails cleanly
    assert runtime.pause_task(task_id) is False

    # Test cancel on completed task fails cleanly
    assert runtime.cancel_task(task_id) is False


def test_orchestrator_step_dependencies_and_context(tmp_path: Path) -> None:
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "test-pkg"\n', encoding="utf-8")
    (tmp_path / "test_ok.py").write_text("def test_ok(): assert True\n", encoding="utf-8")

    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"))

    # Execute multi-step developer command
    res = runtime.run("Inspect my project, run the tests, and tell me whether they pass.")
    assert res.task.state == TaskState.COMPLETED
    assert res.task.plan is not None
    assert len(res.task.plan.steps) == 2
    assert res.task.plan.steps[0].tool_name == "inspect_project"
    assert res.task.plan.steps[1].tool_name == "run_tests"
    assert res.task.plan.steps[1].depends_on == ["step_1"]

