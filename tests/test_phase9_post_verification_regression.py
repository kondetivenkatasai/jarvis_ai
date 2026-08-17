from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from jarvis.application.process_manager import ProcessManager, ProcessRecord
from jarvis.browser.manager import BrowserManager
from jarvis.config import Settings
from jarvis.domain.models import PlanStep, Task, TaskState
from jarvis.models.providers import RuleBasedProvider, deduplicate_plan_steps
from jarvis.orchestrator.orchestrator import TaskOrchestrator
from jarvis.planning.planner import Planner


def test_user_chrome_remains_open_after_normal_cleanup(tmp_path: Path) -> None:
    """Verify that a USER_VISIBLE browser session is NOT closed during normal cleanup."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)
    manager.ownership = "USER_VISIBLE"

    res = manager.cleanup(force=False)
    assert res["browser_open"] is True
    assert res["closed"] is False
    assert "remains open" in res["message"]


def test_temporary_isolated_browser_is_cleaned_up(tmp_path: Path) -> None:
    """Verify that a TEMP_AUTOMATION browser session is cleaned up."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)
    manager.ownership = "TEMP_AUTOMATION"

    res = manager.cleanup(force=False)
    assert res["closed"] is True
    assert res["browser_open"] is False


def test_attached_browser_is_not_closed(tmp_path: Path) -> None:
    """Verify attached browser ownership is preserved."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)
    manager.ownership = "USER_OWNED"

    res = manager.cleanup(force=False)
    assert res["browser_open"] is True
    assert res["closed"] is False


def test_process_manager_never_terminates_user_owned_process() -> None:
    """Verify that ProcessManager cleanup_process rejects user-owned processes."""
    pm = ProcessManager()
    rec = ProcessRecord(
        process_id="user_calc_123",
        pid=99999,
        owner="user",
        executable="Calculator.exe",
        launched_by_jarvis=False,
    )
    pm.register_record(rec)

    res = pm.cleanup_process("user_calc_123")
    assert res["stopped"] is False
    assert "Permission denied" in res["message"]


def test_duplicate_open_calculator_steps_deduplicated() -> None:
    """Verify that identical open_application steps are deduplicated."""
    steps = [
        PlanStep(description="Open Calculator", tool_name="open_application", arguments={"application": "calculator"}),
        PlanStep(description="Open Calculator", tool_name="open_application", arguments={"application": "calculator"}),
        PlanStep(description="Evaluate expression", tool_name="calculator", arguments={"expression": "25 * 10"}),
    ]
    deduped = deduplicate_plan_steps(steps)
    assert len(deduped) == 2
    assert deduped[0].tool_name == "open_application"
    assert deduped[1].tool_name == "calculator"


def test_math_query_without_explicit_open_does_not_generate_open_application() -> None:
    """Verify that pure math queries like 'What is 100 divided by 4?' do not generate open_application."""
    provider = RuleBasedProvider()
    tools = [{"name": "calculator"}, {"name": "open_application"}]
    plan = provider.create_plan("What is 100 divided by 4?", tools, [])

    tool_names = [s.tool_name for s in plan.steps]
    assert "calculator" in tool_names
    assert "open_application" not in tool_names


def test_replanning_does_not_repeat_completed_steps() -> None:
    """Verify Planner.replan excludes already completed steps."""
    mock_provider = MagicMock()
    mock_plan = MagicMock()
    mock_plan.steps = [
        PlanStep(description="Open Calculator", tool_name="open_application", arguments={"application": "calculator"}),
        PlanStep(description="Evaluate expression", tool_name="calculator", arguments={"expression": "50 + 25"}),
    ]
    mock_provider.create_plan.return_value = mock_plan

    planner = Planner(mock_provider)
    history = [{"step": 1, "tool_name": "open_application", "arguments": {"application": "calculator"}, "success": True}]

    replan = planner.replan("Open Calculator and calculate 50 plus 25.", [], history, "tool error")
    tool_names = [s.tool_name for s in replan.steps]
    assert "open_application" not in tool_names
    assert "calculator" in tool_names


def test_conditional_workflow_skips_devserver_on_pytest_failure(tmp_path: Path) -> None:
    """Verify conditional workflow skips devserver if test step fails."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    mock_planner = MagicMock()
    mock_tools = MagicMock()
    mock_perms = MagicMock()
    mock_conv = MagicMock()
    mock_work = MagicMock()
    mock_store = MagicMock()
    mock_events = MagicMock()

    from jarvis.domain.models import ToolResult
    mock_run_tests = MagicMock()
    mock_run_tests.name = "run_tests"
    mock_run_tests.execute.return_value = ToolResult(success=False, content="1 failed in 2s")
    mock_tools.get.side_effect = lambda name: mock_run_tests if name == "run_tests" else MagicMock()

    orchestrator = TaskOrchestrator(
        settings, mock_planner, mock_tools, mock_perms, mock_conv, mock_work, mock_store, mock_events
    )

    task = Task(command="run tests and start dev server")
    from jarvis.domain.models import Plan
    task.plan = Plan(
        goal="run tests and start dev server",
        steps=[
            PlanStep(id="s1", sequence=1, description="Run tests", tool_name="run_tests"),
            PlanStep(id="s2", sequence=2, description="Start dev server", tool_name="start_dev_server", depends_on=["s1"]),
        ]
    )

    res = orchestrator.execute_task(task)
    assert res.task.state == TaskState.FAILED
    assert task.plan.steps[1].state.value == "skipped"
