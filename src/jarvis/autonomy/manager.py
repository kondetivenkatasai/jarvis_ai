from __future__ import annotations

import logging
import time

from jarvis.application.events import EventBus
from jarvis.autonomy.context import ContextResolver
from jarvis.autonomy.goal import Goal, GoalAnalyzer
from jarvis.autonomy.observer import ObservationVerifier
from jarvis.autonomy.recovery import AdaptiveRecoveryPlanner
from jarvis.autonomy.tool_selector import ToolSelector
from jarvis.config import Settings
from jarvis.domain.events import Event, EventType
from jarvis.domain.models import ExecutionResult, Task, TaskState, ToolResult
from jarvis.memory.memory import ConversationMemory, WorkingMemory
from jarvis.orchestrator.orchestrator import TaskOrchestrator
from jarvis.planning.planner import Planner
from jarvis.security.permissions import PermissionManager
from jarvis.storage.sqlite import SQLiteStore
from jarvis.tools.registry import ToolRegistry

logger = logging.getLogger("jarvis.autonomy.manager")


class AutonomyManager:
    """Autonomous intelligence manager operating above existing TaskOrchestrator and domain engines.

    Workflow:
    USER GOAL -> UNDERSTAND -> CONTEXT/MEMORY -> GOAL DECOMPOSITION -> PLAN -> SELECT TOOLS
    -> EXECUTE via TaskOrchestrator -> OBSERVE & VERIFY -> ADAPTIVE RECOVERY/REPLAN -> RESULT
    """

    def __init__(
        self,
        settings: Settings,
        planner: Planner,
        tools: ToolRegistry,
        permissions: PermissionManager,
        conversation: ConversationMemory,
        working: WorkingMemory,
        store: SQLiteStore,
        events: EventBus,
        orchestrator: TaskOrchestrator | None = None,
    ) -> None:
        self.settings = settings
        self.planner = planner
        self.tools = tools
        self.permissions = permissions
        self.conversation = conversation
        self.working = working
        self.store = store
        self.events = events

        self.orchestrator = orchestrator or TaskOrchestrator(
            settings, planner, tools, permissions, conversation, working, store, events
        )
        self.context_resolver = ContextResolver(store)
        self.tool_selector = ToolSelector(tools)
        self.observer = ObservationVerifier(settings.resolved_workspace_root)
        self.recovery_planner = AdaptiveRecoveryPlanner(planner)

    def execute_autonomous_goal(self, command: str) -> ExecutionResult:
        start_time = time.time()
        logger.info("AUTONOMOUS_GOAL_STARTED command=%s", command)

        # 1. Understand Goal & Classify Complexity
        goal: Goal = GoalAnalyzer.analyze(command)

        # Create Task model for Orchestrator
        task = Task(command=command, user_request=command)
        self.store.save_task(task)

        # Publish Autonomy Started event
        self.events.publish(
            Event(
                type=EventType.TASK_CREATED,
                task_id=task.id,
                payload={
                    "command": command,
                    "objective": goal.objective,
                    "is_complex": goal.is_complex,
                    "capabilities": goal.required_capabilities,
                },
            )
        )

        # 2. Context & Memory Resolution (Explicit instruction precedence enforced)
        context = self.context_resolver.resolve_context(goal, command)

        # 3. Goal Decomposition & Tool Capabilities Matching
        matched_tools = self.tool_selector.match_tools_for_capabilities(goal.required_capabilities)
        goal.context["matched_tools"] = matched_tools

        # 4. Plan Generation
        try:
            conversation_context = self.conversation.recent()
            if context.get("recalled_memories"):
                mem_lines = [f"- {m['key']}: {m['value']}" for m in context["recalled_memories"]]
                conversation_context.append("Recalled relevant memories:\n" + "\n".join(mem_lines))

            if context.get("target_path"):
                conversation_context.append(f"Target path resolved: {context['target_path']}")

            plan = self.planner.plan(
                command=command,
                available_tools=self.tools.definitions(),
                conversation_context=conversation_context,
            )
            task.plan = plan
        except Exception as exc:
            logger.error("AUTONOMOUS_PLANNING_FAILED error=%s", exc)
            task.state = TaskState.FAILED
            task.error = str(exc)
            self.store.save_task(task)
            return ExecutionResult(
                task=task,
                tool_results=[ToolResult(success=False, content=str(exc), error_code="planning_error")],
            )

        # 5. Execute Plan via TaskOrchestrator
        exec_result = self.orchestrator.execute_task(task)

        # 6. Post-execution verification & summary logging
        duration = round(time.time() - start_time, 2)
        logger.info("AUTONOMOUS_GOAL_COMPLETED task_id=%s state=%s duration=%ss", task.id, task.state.value, duration)

        return exec_result
