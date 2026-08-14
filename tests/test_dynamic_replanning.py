from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from jarvis.application.events import EventBus
from jarvis.config import Settings
from jarvis.domain.models import (
    FailureType,
    PermissionLevel,
    Plan,
    PlanStep,
    Task,
    TaskState,
    ToolResult,
)
from jarvis.memory.memory import ConversationMemory, WorkingMemory
from jarvis.models.providers import ModelProvider
from jarvis.orchestrator.failure import FailureClassifier
from jarvis.orchestrator.orchestrator import TaskOrchestrator
from jarvis.planning.planner import Planner
from jarvis.security.permissions import PermissionManager
from jarvis.storage.sqlite import SQLiteStore
from jarvis.tools.base import Tool
from jarvis.tools.registry import ToolRegistry


class DummyInput(BaseModel):
    attempt: int = 1


class SucceedingTool(Tool[DummyInput]):
    name = "succeeding_tool"
    description = "A tool that succeeds"
    permission_level = PermissionLevel.SAFE
    input_model = DummyInput

    def execute(self, arguments: DummyInput) -> ToolResult:
        return ToolResult(success=True, content="Success")


class FailingTool(Tool[DummyInput]):
    name = "failing_tool"
    description = "A tool that fails recoverably"
    permission_level = PermissionLevel.SAFE
    input_model = DummyInput

    def execute(self, arguments: DummyInput) -> ToolResult:
        return ToolResult(success=False, content="Recoverable tool failure", error_code="tool_error")


class PermissionDeniedTool(Tool[DummyInput]):
    name = "permission_denied_tool"
    description = "A tool that fails due to permission denial"
    permission_level = PermissionLevel.SAFE
    input_model = DummyInput

    def execute(self, arguments: DummyInput) -> ToolResult:
        return ToolResult(success=False, content="Permission denied", error_code="permission_denied")


class DummyModelProvider(ModelProvider):
    def __init__(self, plan_steps: list[PlanStep] | None = None) -> None:
        self.plan_steps = plan_steps or [
            PlanStep(id="s1", sequence=1, description="Step 1", tool_name="succeeding_tool")
        ]

    def create_plan(
        self, command: str, available_tools: list[dict[str, Any]], conversation_context: list[str]
    ) -> Plan:
        return Plan(goal=command, steps=list(self.plan_steps))


class ReplanningModelProvider(ModelProvider):
    def __init__(self) -> None:
        self.call_count = 0
        self.history_received: list[dict[str, Any]] = []

    def create_plan(
        self, command: str, available_tools: list[dict[str, Any]], conversation_context: list[str]
    ) -> Plan:
        self.call_count += 1
        if "Previous execution history" in command or "failed" in command:
            # Plan B alternative step that succeeds
            return Plan(
                goal=command,
                steps=[PlanStep(id="s2", sequence=1, description="Alternative Step", tool_name="succeeding_tool")],
            )
        # Initial Plan A step that fails
        return Plan(
            goal=command,
            steps=[PlanStep(id="s1", sequence=1, description="Failing Step", tool_name="failing_tool")],
        )


def test_successful_task_requires_no_replanning() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        settings = Settings()
        store = SQLiteStore(Path(tmpdir) / "test.sqlite3")
        try:
            registry = ToolRegistry()
            registry.register(SucceedingTool())

            planner = Planner(DummyModelProvider())
            orchestrator = TaskOrchestrator(
                settings,
                planner,
                registry,
                PermissionManager(),
                ConversationMemory(),
                WorkingMemory(),
                store,
                EventBus(),
            )

            task = Task(command="run simple task")
            res = orchestrator.execute_task(task)

            assert res.task.state == TaskState.COMPLETED
            assert task.replans_count == 0
        finally:
            store.close()


def test_recoverable_failure_triggers_replanning_and_succeeds() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        settings = Settings()
        store = SQLiteStore(Path(tmpdir) / "test.sqlite3")
        try:
            registry = ToolRegistry()
            registry.register(FailingTool())
            registry.register(SucceedingTool())

            provider = ReplanningModelProvider()
            planner = Planner(provider)
            orchestrator = TaskOrchestrator(
                settings,
                planner,
                registry,
                PermissionManager(),
                ConversationMemory(),
                WorkingMemory(),
                store,
                EventBus(),
            )

            task = Task(command="run failing task")
            res = orchestrator.execute_task(task)

            assert res.task.state == TaskState.COMPLETED
            assert task.replans_count == 1
            assert provider.call_count >= 2
        finally:
            store.close()


def test_max_replans_limit_enforced() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        settings = Settings()
        store = SQLiteStore(Path(tmpdir) / "test.sqlite3")
        try:
            registry = ToolRegistry()
            registry.register(FailingTool())

            # Provider that keeps generating different failing steps
            class InfiniteFailingProvider(ModelProvider):
                def __init__(self) -> None:
                    self.count = 0

                def create_plan(
                    self, command: str, available_tools: list[dict[str, Any]], conversation_context: list[str]
                ) -> Plan:
                    self.count += 1
                    return Plan(
                        goal=command,
                        steps=[
                            PlanStep(
                                id=f"step_{self.count}",
                                sequence=1,
                                description=f"Attempt {self.count}",
                                tool_name="failing_tool",
                                arguments={"attempt": self.count},
                            )
                        ],
                    )

            provider = InfiniteFailingProvider()
            planner = Planner(provider)
            orchestrator = TaskOrchestrator(
                settings,
                planner,
                registry,
                PermissionManager(),
                ConversationMemory(),
                WorkingMemory(),
                store,
                EventBus(),
            )

            task = Task(command="test max replans", max_replans=3)
            res = orchestrator.execute_task(task)

            assert res.task.state == TaskState.FAILED
            assert task.replans_count == 3
            assert "Unable to complete task after 3 planning attempts" in (res.task.error or "")
            # Fourth attempt must not happen
            assert provider.count == 4  # 1 initial + 3 replans = 4 plan calls max
        finally:
            store.close()


def test_non_recoverable_permission_denied_terminates_immediately() -> None:
    with tempfile.TemporaryDirectory() as tmpdir:
        settings = Settings()
        store = SQLiteStore(Path(tmpdir) / "test.sqlite3")
        try:
            registry = ToolRegistry()
            registry.register(PermissionDeniedTool())

            class CountingProvider(ModelProvider):
                def __init__(self) -> None:
                    self.calls = 0

                def create_plan(
                    self, command: str, available_tools: list[dict[str, Any]], conversation_context: list[str]
                ) -> Plan:
                    self.calls += 1
                    return Plan(
                        goal=command,
                        steps=[
                            PlanStep(id="s1", sequence=1, description="Perm Step", tool_name="permission_denied_tool")
                        ],
                    )

            provider = CountingProvider()
            planner = Planner(provider)
            orchestrator = TaskOrchestrator(
                settings,
                planner,
                registry,
                PermissionManager(),
                ConversationMemory(),
                WorkingMemory(),
                store,
                EventBus(),
            )

            task = Task(command="test non recoverable")
            res = orchestrator.execute_task(task)

            assert res.task.state == TaskState.FAILED
            assert task.replans_count == 0
            assert provider.calls == 1  # No replanning attempted for permission denied
        finally:
            store.close()


def test_failure_classifier_recoverable_checks() -> None:
    assert FailureClassifier.is_recoverable(FailureType.TIMEOUT) is True
    assert FailureClassifier.is_recoverable(FailureType.BROWSER_ERROR) is True
    assert FailureClassifier.is_recoverable(FailureType.TOOL_ERROR) is True
    assert FailureClassifier.is_recoverable(FailureType.PROCESS_ERROR) is True

    assert FailureClassifier.is_recoverable(FailureType.PERMISSION_DENIED) is False
    assert FailureClassifier.is_recoverable(FailureType.USER_CANCELLED) is False
    assert FailureClassifier.is_recoverable(FailureType.VALIDATION_ERROR) is False
    assert FailureClassifier.is_recoverable(FailureType.DEPENDENCY_FAILED) is False
