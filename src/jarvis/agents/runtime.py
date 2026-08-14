from __future__ import annotations

from jarvis.agents.specialists import AgentRouter
from jarvis.application.events import EventBus
from jarvis.config import Settings
from jarvis.domain.events import Event, EventType
from jarvis.domain.models import ExecutionResult, Task, TaskState, ToolResult
from jarvis.memory.memory import ConversationMemory, WorkingMemory
from jarvis.models.providers import ModelProviderError
from jarvis.orchestrator.orchestrator import TaskOrchestrator
from jarvis.planning.planner import Planner
from jarvis.security.permissions import PermissionManager
from jarvis.storage.sqlite import SQLiteStore
from jarvis.tools.registry import ToolRegistry


class AgentRuntime:
    """Orchestrates plan/authorize/execute/observe backed by TaskOrchestrator."""

    def __init__(
        self,
        planner: Planner,
        tools: ToolRegistry,
        permissions: PermissionManager,
        conversation: ConversationMemory,
        working: WorkingMemory,
        store: SQLiteStore,
        events: EventBus,
        router: AgentRouter | None = None,
        settings: Settings | None = None,
    ) -> None:
        self.planner, self.tools, self.permissions = planner, tools, permissions
        self.conversation, self.working, self.store, self.events = conversation, working, store, events
        self.router = router or AgentRouter()
        self.settings = settings or Settings()
        self.max_steps = 20
        self.orchestrator = TaskOrchestrator(
            self.settings,
            self.planner,
            self.tools,
            self.permissions,
            self.conversation,
            self.working,
            self.store,
            self.events,
        )

    def run(self, command: str) -> ExecutionResult:
        task = Task(command=command, user_request=command)
        profile = self.router.route(command)
        task.agent_name = profile.name

        self.events.publish(Event(type=EventType.TASK_CREATED, task_id=task.id))
        self.events.publish(Event(type=EventType.USER_MESSAGE, task_id=task.id, payload={"command": command}))
        self.store.save_task(task)
        self.conversation.add(f"user: {command}")

        try:
            return self.orchestrator.execute_task(task)
        except (KeyError, ValueError, ModelProviderError) as exc:
            task.error = str(exc)
            if task.state in {TaskState.PENDING, TaskState.PLANNING, TaskState.RUNNING, TaskState.WAITING_FOR_CONFIRMATION}:
                task.state = TaskState.FAILED
            self.events.publish(Event(type=EventType.TOOL_FAILED, task_id=task.id, payload={"error": type(exc).__name__}))
            self.events.publish(Event(type=EventType.TASK_FAILED, task_id=task.id, payload={"error": str(exc)}))
            self.store.save_task(task)
            return ExecutionResult(task=task, tool_results=[ToolResult(success=False, content=str(exc), error_code="runtime_error")])

    def pause_task(self, task_id: str) -> bool:
        return self.orchestrator.pause_task(task_id)

    def resume_task(self, task_id: str) -> ExecutionResult | None:
        return self.orchestrator.resume_task(task_id)

    def cancel_task(self, task_id: str) -> bool:
        return self.orchestrator.cancel_task(task_id)
