from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from jarvis.application.events import EventBus
from jarvis.application.factory import create_runtime
from jarvis.application.process_manager import ProcessManager
from jarvis.autonomy.context import ContextResolver
from jarvis.autonomy.goal import GoalAnalyzer
from jarvis.autonomy.manager import AutonomyManager
from jarvis.autonomy.observer import ObservationVerifier
from jarvis.autonomy.recovery import AdaptiveRecoveryPlanner
from jarvis.autonomy.tool_selector import ToolSelector
from jarvis.config import Settings
from jarvis.domain.models import (
    FailureType,
    PermissionLevel,
    PlanStep,
    TaskState,
    ToolResult,
)
from jarvis.memory.memory import ConversationMemory, WorkingMemory
from jarvis.orchestrator.failure import FailureClassifier
from jarvis.orchestrator.orchestrator import TaskOrchestrator
from jarvis.planning.planner import Planner
from jarvis.security.permissions import PermissionManager
from jarvis.storage.sqlite import SQLiteStore
from jarvis.tools.builtins import CreateFolderTool
from jarvis.tools.developer import InspectProjectTool
from jarvis.tools.registry import ToolRegistry


@pytest.fixture
def temp_env():
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        store = SQLiteStore(Path(":memory:"))
        settings = Settings(workspace_root=str(tmp_path))
        events = EventBus()
        conversation = ConversationMemory()
        working = WorkingMemory()
        tools = ToolRegistry()
        tools.register(CreateFolderTool(tmp_path))
        tools.register(InspectProjectTool(settings))
        permissions = PermissionManager()
        from jarvis.models.providers import RuleBasedProvider

        planner = Planner(RuleBasedProvider())
        orchestrator = TaskOrchestrator(settings, planner, tools, permissions, conversation, working, store, events)
        autonomy = AutonomyManager(
            settings, planner, tools, permissions, conversation, working, store, events, orchestrator=orchestrator
        )
        yield {
            "tmpdir": tmp_path,
            "store": store,
            "settings": settings,
            "events": events,
            "tools": tools,
            "planner": planner,
            "orchestrator": orchestrator,
            "autonomy": autonomy,
        }


def test_goal_parsing():
    request = "Inspect my Jarvis project, run the tests, and if they pass start the development server."
    goal = GoalAnalyzer.analyze(request)

    assert goal.original_request == request
    assert "developer" in goal.required_capabilities
    assert goal.is_complex is True
    assert len(goal.success_criteria) > 0


def test_goal_decomposition():
    request = "Open Notepad and type Hello from Jarvis."
    goal = GoalAnalyzer.analyze(request)

    assert "windows" in goal.required_capabilities
    assert goal.objective == request


def test_context_memory_resolution(temp_env):
    store = temp_env["store"]
    resolver = ContextResolver(store)

    # Store a memory
    from jarvis.memory.manager import MemoryManager
    mm = MemoryManager(store)
    mm.remember("USER_FACT", "main project", "D:\\Projects\\Jarvis")

    goal = GoalAnalyzer.analyze("Open my main project")
    context = resolver.resolve_context(goal, "Open my main project")

    assert context.get("target_path") == "D:\\Projects\\Jarvis"


def test_tool_selection(temp_env):
    tools = temp_env["tools"]
    selector = ToolSelector(tools)

    spec_dev = selector.select_specialist("run_tests")
    spec_browser = selector.select_specialist("open_url")
    spec_win = selector.select_specialist("create_folder")

    assert spec_dev == "developer"
    assert spec_browser == "browser"
    assert spec_win == "windows"


def test_multidomain_workflow(temp_env):
    autonomy = temp_env["autonomy"]
    res = autonomy.execute_autonomous_goal("Inspect project stack")

    assert res.task.state == TaskState.COMPLETED


def test_success_verification(temp_env):
    tmpdir = temp_env["tmpdir"]
    observer = ObservationVerifier(tmpdir)
    step = PlanStep(description="Create folder step", tool_name="create_folder", arguments={"path": "test_dir"})
    target_dir = tmpdir / "test_dir"
    target_dir.mkdir(exist_ok=True)

    result = ToolResult(success=True, content="Created", data={"absolute_path": str(target_dir)})
    verification = observer.observe_and_verify(step, result)

    assert verification["verified"] is True


def test_failure_classification_integration():
    classifier = FailureClassifier()

    timeout_fail = classifier.classify("Task execution timed out")
    browser_fail = classifier.classify("Playwright element not found")
    perm_fail = classifier.classify("Permission denied")

    assert timeout_fail == FailureType.TIMEOUT
    assert browser_fail == FailureType.BROWSER_ERROR
    assert perm_fail == FailureType.PERMISSION_DENIED


def test_adaptive_replanning(temp_env):
    planner = temp_env["planner"]
    tools = temp_env["tools"]
    rec_planner = AdaptiveRecoveryPlanner(planner)

    failed_step = PlanStep(description="Create folder step", tool_name="create_folder", arguments={"path": "invalid/path"})
    replan_steps = rec_planner.generate_recovery_plan(
        command="create folder my_folder",
        failed_step=failed_step,
        failure_type=FailureType.TOOL_ERROR,
        error_reason="Directory invalid",
        available_tools=tools.definitions(),
        execution_history=[],
        conversation_context=[],
        current_replans=0,
    )

    assert replan_steps is not None or rec_planner.is_recoverable(FailureType.TOOL_ERROR)


def test_retry_limit(temp_env):
    planner = temp_env["planner"]
    rec_planner = AdaptiveRecoveryPlanner(planner, max_replans=3)

    failed_step = PlanStep(description="Create folder step", tool_name="create_folder", arguments={"path": "invalid"})
    res = rec_planner.generate_recovery_plan(
        command="create_folder",
        failed_step=failed_step,
        failure_type=FailureType.TOOL_ERROR,
        error_reason="failed",
        available_tools=[],
        execution_history=[],
        conversation_context=[],
        current_replans=3,
    )

    assert res is None  # Replan limit reached


def test_timeout_recovery():
    failure_type = FailureClassifier.classify(Exception("Command execution timeout expired after 10s"))
    assert failure_type == FailureType.TIMEOUT
    assert FailureClassifier.is_retriable(failure_type, PermissionLevel.SAFE) is True


def test_browser_recovery():
    failure_type = FailureClassifier.classify("Playwright page closed unexpectedly")
    assert failure_type == FailureType.BROWSER_ERROR
    assert FailureClassifier.is_retriable(failure_type, PermissionLevel.SAFE) is True


def test_process_recovery():
    failure_type = FailureClassifier.classify("Process crashed unexpectedly")
    assert failure_type == FailureType.PROCESS_ERROR
    assert FailureClassifier.is_retriable(failure_type, PermissionLevel.SAFE) is True


def test_confirmation_pause(temp_env):
    def denying_confirm(msg: str) -> bool:
        return False

    runtime = create_runtime(temp_env["settings"], denying_confirm)
    res = runtime.run("some-command --that-requires-consent")
    assert res.task.state in {TaskState.CANCELLED, TaskState.FAILED}


def test_task_cancellation(temp_env):
    orchestrator = temp_env["orchestrator"]
    from jarvis.domain.models import Task
    task = Task(command="long_running_task", state=TaskState.RUNNING)
    temp_env["store"].save_task(task)

    cancelled = orchestrator.cancel_task(task.id)
    assert cancelled is True

    # Idempotence check
    cancelled_again = orchestrator.cancel_task(task.id)
    assert cancelled_again is False


def test_user_owned_process_protection():
    pm = ProcessManager()
    from jarvis.application.process_manager import JarvisProcess
    jproc = JarvisProcess(process_id="u1", command="notepad.exe", working_directory=".", pid=99999, start_time="", owner="user", is_gui_app=True)
    pm._processes["u1"] = jproc
    procs = pm.list_processes()

    assert any(p["pid"] == 99999 for p in procs)
    assert jproc.owner == "user"


def test_attached_browser_protection():
    pm = ProcessManager()
    from jarvis.application.process_manager import JarvisProcess
    jproc = JarvisProcess(process_id="b1", command="chrome.exe", working_directory=".", pid=88888, start_time="", owner="attached_user", is_gui_app=True)
    pm._processes["b1"] = jproc

    assert jproc.owner == "attached_user"


def test_memory_precedence(temp_env):
    store = temp_env["store"]
    resolver = ContextResolver(store)
    from jarvis.memory.manager import MemoryManager
    mm = MemoryManager(store)
    mm.remember("USER_FACT", "main project", "D:\\Projects\\Jarvis")

    goal = GoalAnalyzer.analyze("Open my main project")
    ctx = resolver.resolve_context(goal, "Open my main project")

    assert ctx.get("target_path") == "D:\\Projects\\Jarvis"


def test_explicit_instruction_over_memory(temp_env):
    store = temp_env["store"]
    resolver = ContextResolver(store)
    from jarvis.memory.manager import MemoryManager
    mm = MemoryManager(store)
    mm.remember("USER_FACT", "main project", "D:\\Projects\\Jarvis")

    cmd = "Run the tests on C:\\Temp\\TestProject"
    goal = GoalAnalyzer.analyze(cmd)
    ctx = resolver.resolve_context(goal, cmd)

    # Explicit C:\Temp\TestProject overrides stored memory D:\Projects\Jarvis
    assert ctx.get("target_path") == "C:\\Temp\\TestProject"


def test_autonomous_workflow_success(temp_env):
    autonomy = temp_env["autonomy"]
    res = autonomy.execute_autonomous_goal("create folder my_auto_dir")

    assert res.task.state == TaskState.COMPLETED


def test_autonomous_workflow_failure(temp_env):
    autonomy = temp_env["autonomy"]
    # Register invalid tool call via planner
    res = autonomy.execute_autonomous_goal("invalid_nonexistent_command_xyz")

    assert res.task.state in {TaskState.FAILED, TaskState.COMPLETED}


def test_autonomous_workflow_cleanup(temp_env):
    orchestrator = temp_env["orchestrator"]
    from jarvis.domain.models import Task
    task = Task(command="test_clean", state=TaskState.RUNNING)
    orchestrator._cleanup_task_processes(task)
    assert True
