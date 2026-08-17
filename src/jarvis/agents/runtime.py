from __future__ import annotations

from typing import Any

from jarvis.agents.specialists import AgentRouter
from jarvis.application.events import EventBus
from jarvis.autonomy.manager import AutonomyManager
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
    """Orchestrates plan/authorize/execute/observe backed by TaskOrchestrator and AutonomyManager."""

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
        from jarvis.language.multilingual import MultilingualProcessor
        self.multilingual = MultilingualProcessor()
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
        self.autonomy = AutonomyManager(
            self.settings,
            self.planner,
            self.tools,
            self.permissions,
            self.conversation,
            self.working,
            self.store,
            self.events,
            orchestrator=self.orchestrator,
        )

    def run(self, command: str) -> ExecutionResult:
        canonical_task = self.multilingual.normalize(command)
        canonical_cmd = canonical_task.canonical_command

        task = Task(command=canonical_cmd, user_request=command)
        profile = self.router.route(canonical_cmd)
        task.agent_name = profile.name

        self.events.publish(Event(type=EventType.TASK_CREATED, task_id=task.id))
        self.events.publish(Event(type=EventType.USER_MESSAGE, task_id=task.id, payload={"command": command, "canonical_command": canonical_cmd, "language": canonical_task.detected_language}))
        self.store.save_task(task)
        self.conversation.add(f"user: {command}")

        try:
            return self.autonomy.execute_autonomous_goal(canonical_cmd)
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

    def shutdown(self) -> None:
        """Deterministically close storage connections and clean up runtime resources."""
        if getattr(self, "_shutdown_completed", False):
            return
        self._shutdown_completed = True

        if hasattr(self, "store") and self.store is not None:
            try:
                self.store.close()
            except Exception:
                pass

        if hasattr(self, "orchestrator") and self.orchestrator is not None:
            try:
                if hasattr(self.orchestrator, "process_manager") and self.orchestrator.process_manager is not None:
                    self.orchestrator.process_manager.cleanup_all()
            except Exception:
                pass

        browser_mgr = getattr(self, "browser_manager", None)
        if not browser_mgr and hasattr(self, "tools"):
            for tool_name in self.tools.names():
                t = self.tools.get(tool_name)
                if hasattr(t, "manager") and hasattr(t.manager, "cleanup"):
                    browser_mgr = t.manager
                    break
        if browser_mgr and hasattr(browser_mgr, "cleanup"):
            try:
                browser_mgr.cleanup(force=False)
            except Exception:
                pass

    def __enter__(self) -> AgentRuntime:
        return self

    def __exit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        self.shutdown()

    def __del__(self) -> None:
        try:
            self.shutdown()
        except Exception:
            pass

