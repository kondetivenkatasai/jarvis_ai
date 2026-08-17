from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

from pydantic import BaseModel

from jarvis.application.events import EventBus
from jarvis.application.process_manager import JarvisProcess, ProcessManager, ProcessRecord
from jarvis.config import Settings
from jarvis.desktop.adapters.base import CalculatorAdapter
from jarvis.desktop.app_registry import AppRegistry
from jarvis.desktop.launcher import AppLauncher
from jarvis.desktop.manager import DesktopManager
from jarvis.desktop.window_manager import WindowInfo, WindowManager
from jarvis.domain.models import (
    PermissionLevel,
    Plan,
    PlanStep,
    StepState,
    Task,
    TaskState,
    ToolResult,
)
from jarvis.memory.memory import ConversationMemory, WorkingMemory
from jarvis.models.providers import ModelProvider, RuleBasedProvider
from jarvis.orchestrator.orchestrator import TaskOrchestrator, get_action_signature
from jarvis.planning.planner import Planner
from jarvis.security.permissions import PermissionManager
from jarvis.storage.sqlite import SQLiteStore
from jarvis.tools.base import Tool
from jarvis.tools.builtins import CalculatorTool, OpenApplicationTool
from jarvis.tools.registry import ToolRegistry


class DummyInput(BaseModel):
    value: str = "test"


class SucceedingDummyTool(Tool[DummyInput]):
    name = "succeeding_tool"
    description = "Succeeds"
    permission_level = PermissionLevel.SAFE
    input_model = DummyInput

    def execute(self, arguments: DummyInput) -> ToolResult:
        return ToolResult(success=True, content="Success")


class FlakyFailingTool(Tool[DummyInput]):
    name = "flaky_failing_tool"
    description = "Fails once then succeeds"
    permission_level = PermissionLevel.SAFE
    input_model = DummyInput

    def __init__(self) -> None:
        self.attempts = 0

    def execute(self, arguments: DummyInput) -> ToolResult:
        self.attempts += 1
        if self.attempts == 1:
            return ToolResult(success=False, content="First attempt failed", error_code="tool_error")
        return ToolResult(success=True, content="Success on retry")


class AlwaysFailingTool(Tool[DummyInput]):
    name = "always_failing_tool"
    description = "Always fails"
    permission_level = PermissionLevel.SAFE
    input_model = DummyInput

    def execute(self, arguments: DummyInput) -> ToolResult:
        return ToolResult(success=False, content="Always fails", error_code="tool_error")


# 1. test_completed_step_survives_replan
def test_completed_step_survives_replan() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SQLiteStore(Path(tmpdir) / "test.sqlite3")
        try:
            settings = Settings()
            registry = ToolRegistry()
            registry.register(SucceedingDummyTool())
            flaky = FlakyFailingTool()
            registry.register(flaky)

            class ReplanProvider(ModelProvider):
                def __init__(self) -> None:
                    self.count = 0

                def create_plan(self, command: str, available_tools: list[dict[str, Any]], conversation_context: list[str]) -> Plan:
                    self.count += 1
                    if "Previous execution history" in command:
                        return Plan(
                            goal=command,
                            steps=[
                                PlanStep(id="s1", sequence=1, description="Step 1", tool_name="succeeding_tool"),
                                PlanStep(id="s2", sequence=2, description="Step 2", tool_name="flaky_failing_tool"),
                            ],
                        )
                    return Plan(
                        goal=command,
                        steps=[
                            PlanStep(id="s1", sequence=1, description="Step 1", tool_name="succeeding_tool"),
                            PlanStep(id="s2", sequence=2, description="Step 2", tool_name="flaky_failing_tool"),
                        ],
                    )

            orchestrator = TaskOrchestrator(
                settings, Planner(ReplanProvider()), registry, PermissionManager(),
                ConversationMemory(), WorkingMemory(), store, EventBus()
            )
            task = Task(command="test replan step survival")
            res = orchestrator.execute_task(task)
            assert res.task.state == TaskState.COMPLETED
            assert task.plan is not None
            assert task.plan.steps[0].state == StepState.COMPLETED
        finally:
            store.close()


# 2. test_replan_does_not_duplicate_successful_action
def test_replan_does_not_duplicate_successful_action() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SQLiteStore(Path(tmpdir) / "test.sqlite3")
        try:
            settings = Settings()
            registry = ToolRegistry()
            succ = SucceedingDummyTool()
            registry.register(succ)
            flaky = FlakyFailingTool()
            registry.register(flaky)

            class MultiStepProvider(ModelProvider):
                def create_plan(self, command: str, available_tools: list[dict[str, Any]], conversation_context: list[str]) -> Plan:
                    return Plan(
                        goal=command,
                        steps=[
                            PlanStep(id="s1", sequence=1, description="Step 1", tool_name="succeeding_tool"),
                            PlanStep(id="s2", sequence=2, description="Step 2", tool_name="flaky_failing_tool"),
                        ],
                    )

            orchestrator = TaskOrchestrator(
                settings, Planner(MultiStepProvider()), registry, PermissionManager(),
                ConversationMemory(), WorkingMemory(), store, EventBus()
            )
            task = Task(command="test no duplication")
            res = orchestrator.execute_task(task)
            assert res.task.state == TaskState.COMPLETED
            signatures = [get_action_signature(s) for s in task.plan.steps]
            assert signatures.count(get_action_signature("succeeding_tool")) == 1
        finally:
            store.close()


# 3. test_duplicate_action_signature_is_blocked
def test_duplicate_action_signature_is_blocked() -> None:
    sig1 = get_action_signature("open_application", {"application": "Calculator"})
    sig2 = get_action_signature("open_application", {"application": "calc.exe"})
    sig3 = get_action_signature("open_application", {"application": "calculatorapp.exe"})
    assert sig1 == sig2 == sig3 == "open_application|application=calculator"


# 4. test_replan_only_retries_failed_step
def test_replan_only_retries_failed_step() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SQLiteStore(Path(tmpdir) / "test.sqlite3")
        try:
            settings = Settings()
            registry = ToolRegistry()
            registry.register(SucceedingDummyTool())
            flaky = FlakyFailingTool()
            registry.register(flaky)

            orchestrator = TaskOrchestrator(
                settings, Planner(RuleBasedProvider()), registry, PermissionManager(),
                ConversationMemory(), WorkingMemory(), store, EventBus()
            )
            task = Task(command="test replan only failed")
            task.plan = Plan(
                goal="test replan only failed",
                steps=[
                    PlanStep(id="s1", sequence=1, description="Step 1", tool_name="succeeding_tool"),
                    PlanStep(id="s2", sequence=2, description="Step 2", tool_name="flaky_failing_tool"),
                ],
            )
            res = orchestrator.execute_task(task)
            assert res.task.state == TaskState.COMPLETED
            assert len(task.plan.steps) == 2
        finally:
            store.close()


# 5. test_calculator_multiple_by_natural_language
def test_calculator_multiple_by_natural_language() -> None:
    adapter = CalculatorAdapter()
    clean_exp, val = adapter._normalize_expression("25 multiple by 10")
    assert clean_exp == "25*10"
    assert val == 250


# 6. test_calculator_multiplied_by_natural_language
def test_calculator_multiplied_by_natural_language() -> None:
    adapter = CalculatorAdapter()
    clean_exp, val = adapter._normalize_expression("25 multiplied by 10")
    assert clean_exp == "25*10"
    assert val == 250


# 7. test_calculator_times_natural_language
def test_calculator_times_natural_language() -> None:
    adapter = CalculatorAdapter()
    clean_exp, val = adapter._normalize_expression("25 times 10")
    assert clean_exp == "25*10"
    assert val == 250


# 8. test_calculator_x_natural_language
def test_calculator_x_natural_language() -> None:
    adapter = CalculatorAdapter()
    clean_exp, val = adapter._normalize_expression("25 x 10")
    assert clean_exp == "25*10"
    assert val == 250


# 9. test_calculator_expression_returns_250
def test_calculator_expression_returns_250() -> None:
    tool = CalculatorTool()
    res = tool.execute(tool.input_model(expression="25 multiple by 10"))
    assert res.success is True
    assert res.content == "250"
    assert res.data["value"] == 250


# 10. test_calculator_expression_returns_3125
def test_calculator_expression_returns_3125() -> None:
    tool = CalculatorTool()
    res = tool.execute(tool.input_model(expression="125 multiplied by 25"))
    assert res.success is True
    assert res.content == "3125"
    assert res.data["value"] == 3125


# 11. test_existing_calculator_is_reused
def test_existing_calculator_is_reused() -> None:
    wm = WindowManager()
    pm = ProcessManager()
    pm.reset_singleton()
    reg = AppRegistry()
    launcher = AppLauncher(reg, wm, pm)

    mock_win = WindowInfo(hwnd=1001, title="Calculator", pid=5000, class_name="CalcFrame", is_visible=True, is_iconic=False, owner="user")
    with patch.object(wm, "find_window", return_value=mock_win), patch.object(wm, "focus_window", return_value=True):
        res = launcher.open_application("calculator")
        assert res["success"] is True
        assert res["already_running"] is True
        assert res["pid"] == 5000
        assert res["hwnd"] == 1001


# 12. test_existing_user_calculator_is_not_killed
def test_existing_user_calculator_is_not_killed() -> None:
    wm = WindowManager()
    pm = ProcessManager()
    pm.reset_singleton()
    desktop = DesktopManager(window_manager=wm, process_manager=pm)

    mock_win = WindowInfo(hwnd=2002, title="Calculator", pid=6000, class_name="CalcFrame", is_visible=True, is_iconic=False, owner="user")
    with patch.object(wm, "find_window", return_value=mock_win), patch.object(wm, "close_window", return_value=False):
        res = desktop.close_application("calculator")
        assert res["success"] is False
        assert "Permission denied" in res["message"]


# 13. test_jarvis_owned_calculator_cleanup
def test_jarvis_owned_calculator_cleanup() -> None:
    pm = ProcessManager()
    pm.reset_singleton()

    jproc = JarvisProcess(
        process_id="proc_calc_1", command="calc.exe", working_directory=".",
        pid=7000, start_time="2026-08-15T00:00:00Z", status="running", owner="jarvis", is_gui_app=False
    )
    pm._processes["proc_calc_1"] = jproc

    rec = ProcessRecord(
        process_id="proc_calc_1", pid=7000, hwnd=3003, owner="jarvis", executable="calc.exe", launched_by_jarvis=True
    )
    pm.register_record(rec)

    with patch("subprocess.Popen"):
        res = pm.cleanup_process("proc_calc_1")
        assert res["stopped"] is True
        assert pm.get_record("proc_calc_1") is not None


# 14. test_calculator_launcher_stub_ownership
def test_calculator_launcher_stub_ownership() -> None:
    wm = WindowManager()
    pm = ProcessManager()
    pm.reset_singleton()
    launcher = AppLauncher(AppRegistry(), wm, pm)

    mock_jproc = JarvisProcess(
        process_id="calc_stub_id", command="calc.exe", working_directory=".",
        pid=21964, start_time="2026-08-15T00:00:00Z", status="running", owner="jarvis", is_gui_app=True
    )
    mock_win = WindowInfo(hwnd=2033228, title="Calculator", pid=11092, class_name="ApplicationFrameWindow", is_visible=True, is_iconic=False, owner="jarvis")

    with patch.object(wm, "find_window", side_effect=[None, mock_win]), \
         patch.object(pm, "start_process", return_value=mock_jproc), \
         patch.object(wm, "focus_window", return_value=True), \
         patch.object(Path, "is_file", return_value=True):

        res = launcher.open_application("calculator")
        assert res["success"] is True
        assert res["pid"] == 11092
        assert res["launcher_pid"] == 21964
        assert res["hwnd"] == 2033228
        assert wm.is_jarvis_owned(2033228, 11092) is True
        assert wm.is_jarvis_owned(0, 21964) is True


# 15. test_actual_window_owner_pid_resolution
def test_actual_window_owner_pid_resolution() -> None:
    wm = WindowManager()
    wm.register_owned_pid(21964)
    wm.register_owned_pid(11092)
    wm.register_owned_hwnd(2033228)

    assert wm.is_jarvis_owned(2033228) is True
    assert wm.is_jarvis_owned(0, 11092) is True
    assert wm.is_jarvis_owned(0, 21964) is True
    assert wm.is_jarvis_owned(0, 99999) is False


# 16. test_duplicate_calculator_launch_prevention
def test_duplicate_calculator_launch_prevention() -> None:
    wm = WindowManager()
    pm = ProcessManager()
    pm.reset_singleton()
    launcher = AppLauncher(AppRegistry(), wm, pm)

    mock_win = WindowInfo(hwnd=2033228, title="Calculator", pid=11092, class_name="ApplicationFrameWindow", is_visible=True, is_iconic=False, owner="jarvis")
    with patch.object(wm, "find_window", return_value=mock_win), \
         patch.object(wm, "focus_window", return_value=True), \
         patch.object(pm, "start_process") as mock_start:

        res = launcher.open_application("calculator")
        assert res["already_running"] is True
        mock_start.assert_not_called()


# 17. test_autonomous_calculator_workflow
def test_autonomous_calculator_workflow() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SQLiteStore(Path(tmpdir) / "test.sqlite3")
        try:
            settings = Settings()
            registry = ToolRegistry()
            calc_tool = CalculatorTool()
            registry.register(calc_tool)

            class DirectPlanProvider(ModelProvider):
                def create_plan(self, command: str, available_tools: list[dict[str, Any]], conversation_context: list[str]) -> Plan:
                    return Plan(
                        goal=command,
                        steps=[PlanStep(id="s1", sequence=1, description="Evaluate 25 multiple by 10", tool_name="calculator", arguments={"expression": "25 multiple by 10"})]
                    )

            orchestrator = TaskOrchestrator(
                settings, Planner(DirectPlanProvider()), registry, PermissionManager(),
                ConversationMemory(), WorkingMemory(), store, EventBus()
            )
            task = Task(command="calculate 25 multiple by 10")
            res = orchestrator.execute_task(task)
            assert res.task.state == TaskState.COMPLETED
            assert res.tool_results[-1].content == "250"
        finally:
            store.close()


# 18. test_failed_calculation_replans_without_reopening
def test_failed_calculation_replans_without_reopening() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SQLiteStore(Path(tmpdir) / "test.sqlite3")
        try:
            settings = Settings()
            registry = ToolRegistry()
            registry.register(SucceedingDummyTool())
            flaky = FlakyFailingTool()
            registry.register(flaky)

            orchestrator = TaskOrchestrator(
                settings, Planner(RuleBasedProvider()), registry, PermissionManager(),
                ConversationMemory(), WorkingMemory(), store, EventBus()
            )
            task = Task(command="test calculation replan without reopening")
            task.plan = Plan(
                goal=task.command,
                steps=[
                    PlanStep(id="s1", sequence=1, description="Open calculator", tool_name="succeeding_tool", arguments={"value": "calc"}),
                    PlanStep(id="s2", sequence=2, description="Evaluate expression", tool_name="flaky_failing_tool", arguments={"value": "25*10"}),
                ]
            )
            res = orchestrator.execute_task(task)
            assert res.task.state == TaskState.COMPLETED
            step_names = [s.description for s in task.plan.steps]
            assert step_names.count("Open calculator") == 1
        finally:
            store.close()


# 19. test_replanning_has_bounded_attempts
def test_replanning_has_bounded_attempts() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SQLiteStore(Path(tmpdir) / "test.sqlite3")
        try:
            settings = Settings()
            registry = ToolRegistry()
            registry.register(AlwaysFailingTool())

            class InfiniteProvider(ModelProvider):
                def __init__(self) -> None:
                    self.count = 0

                def create_plan(self, command: str, available_tools: list[dict[str, Any]], conversation_context: list[str]) -> Plan:
                    self.count += 1
                    return Plan(
                        goal=command,
                        steps=[PlanStep(id=f"step_{self.count}", sequence=1, description=f"Attempt {self.count}", tool_name="always_failing_tool", arguments={"value": f"v{self.count}"})],
                    )

            provider = InfiniteProvider()
            orchestrator = TaskOrchestrator(
                settings, Planner(provider), registry, PermissionManager(),
                ConversationMemory(), WorkingMemory(), store, EventBus()
            )
            task = Task(command="test bounded attempts", max_replans=3)
            res = orchestrator.execute_task(task)
            assert res.task.state == TaskState.FAILED
            assert task.replans_count == 3
            assert provider.count == 4
        finally:
            store.close()


# 20. test_replanning_does_not_repeat_identical_plan
def test_replanning_does_not_repeat_identical_plan() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SQLiteStore(Path(tmpdir) / "test.sqlite3")
        try:
            settings = Settings()
            registry = ToolRegistry()
            registry.register(AlwaysFailingTool())

            class IdenticalProvider(ModelProvider):
                def create_plan(self, command: str, available_tools: list[dict[str, Any]], conversation_context: list[str]) -> Plan:
                    return Plan(
                        goal=command,
                        steps=[PlanStep(id="s1", sequence=1, description="Same step", tool_name="always_failing_tool", arguments={"value": "fixed"})],
                    )

            orchestrator = TaskOrchestrator(
                settings, Planner(IdenticalProvider()), registry, PermissionManager(),
                ConversationMemory(), WorkingMemory(), store, EventBus()
            )
            task = Task(command="test no identical plan loop", max_replans=3)
            res = orchestrator.execute_task(task)
            assert res.task.state == TaskState.FAILED
            assert "Unable to complete task" in (task.error or "")
        finally:
            store.close()


# 21. test_extract_math_expression_strips_app_names_and_wrappers
def test_extract_math_expression_strips_app_names_and_wrappers() -> None:
    from jarvis.models.providers import extract_math_expression
    from jarvis.tools.builtins import CalculatorInput, CalculatorTool

    tool = CalculatorTool()
    test_cases = [
        ("Calculate 25 times 10 in Calculator.", "25 times 10", 250),
        ("Calculate 25 times 10 using Calculator.", "25 times 10", 250),
        ("Use Calculator to calculate 25 times 10.", "25 times 10", 250),
        ("Calculator: 25 times 10.", "25 times 10", 250),
        ("Calculate 125 multiplied by 25.", "125 multiplied by 25", 3125),
        ("Calculate 50 plus 25.", "50 plus 25", 75),
        ("Calculate 100 minus 35.", "100 minus 35", 65),
        ("Calculate 100 divided by 4.", "100 divided by 4", 25),
        ("Calculate 25 x 10.", "25 x 10", 250),
        ("Calculate 25 * 10.", "25 * 10", 250),
    ]

    for raw_cmd, expected_expr, expected_val in test_cases:
        extracted = extract_math_expression(raw_cmd)
        assert extracted == expected_expr, f"Failed extraction for '{raw_cmd}': got '{extracted}'"
        assert "calculator" not in extracted.lower()
        res = tool.execute(CalculatorInput(expression=extracted))
        assert res.success, f"Failed execution for '{raw_cmd}': {res.content}"
        assert res.data["value"] == expected_val, f"Failed value for '{raw_cmd}': got {res.data['value']}"


# 22. test_calculator_operator_precedence
def test_calculator_operator_precedence() -> None:
    from jarvis.tools.builtins import CalculatorInput, CalculatorTool

    tool = CalculatorTool()
    cases = [
        ("2 plus 3 times 4", 14),
        ("10 minus 2 times 3", 4),
        ("100 divided by 4 plus 5", 30),
    ]
    for expr, expected in cases:
        res = tool.execute(CalculatorInput(expression=expr))
        assert res.success, f"Failed for {expr}: {res.content}"
        assert res.data["value"] == expected, f"Failed value for {expr}: got {res.data['value']}"


# 23. test_autonomous_calculator_in_calculator_phrase_end_to_end
def test_autonomous_calculator_in_calculator_phrase_end_to_end() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        store = SQLiteStore(Path(tmpdir) / "test.sqlite3")
        try:
            settings = Settings()
            registry = ToolRegistry()
            registry.register(OpenApplicationTool())
            registry.register(CalculatorTool())

            orchestrator = TaskOrchestrator(
                settings, Planner(RuleBasedProvider()), registry, PermissionManager(),
                ConversationMemory(), WorkingMemory(), store, EventBus()
            )
            task = Task(command="Calculate 25 times 10 in Calculator.")
            res = orchestrator.execute_task(task)
            assert res.task.state == TaskState.COMPLETED
            assert res.tool_results[-1].content == "250"
            open_count = sum(1 for s in task.plan.steps if s.tool_name == "open_application")
            assert open_count == 1
            assert task.replans_count == 0
        finally:
            store.close()

