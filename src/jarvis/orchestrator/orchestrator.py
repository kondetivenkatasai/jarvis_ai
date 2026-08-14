from __future__ import annotations

import logging
import os
import time
from datetime import UTC, datetime
from typing import Any

from jarvis.application.events import EventBus
from jarvis.application.process_manager import ProcessManager
from jarvis.config import Settings
from jarvis.domain.events import Event, EventType
from jarvis.domain.models import (
    ExecutionResult,
    PermissionLevel,
    StepState,
    Task,
    TaskState,
    ToolResult,
)
from jarvis.domain.state_machine import transition_task
from jarvis.memory.memory import ConversationMemory, WorkingMemory
from jarvis.memory.vector_memory import VectorMemoryStore
from jarvis.orchestrator.failure import FailureClassifier
from jarvis.orchestrator.verifier import StepVerifier
from jarvis.planning.planner import Planner
from jarvis.security.permissions import PermissionManager
from jarvis.storage.sqlite import SQLiteStore
from jarvis.tools.registry import ToolRegistry

logger = logging.getLogger("jarvis.orchestrator")


class TaskOrchestrator:
    """Core autonomous workflow engine managing step execution, verification, retries, replanning, and lifecycle."""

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
    ) -> None:
        self.settings = settings
        self.planner = planner
        self.tools = tools
        self.permissions = permissions
        self.conversation = conversation
        self.working = working
        self.store = store
        self.events = events
        self.verifier = StepVerifier(settings.resolved_workspace_root)
        self.process_manager = ProcessManager()
        self.vector_store = VectorMemoryStore(self.store)

        self.max_step_attempts = int(os.getenv("JARVIS_MAX_STEP_ATTEMPTS", "2"))
        self.max_replans = int(os.getenv("JARVIS_MAX_REPLANS", "3"))
        self.max_task_duration = int(os.getenv("JARVIS_MAX_TASK_DURATION", "600"))

    def execute_task(self, task: Task) -> ExecutionResult:
        start_time = time.time()
        results: list[ToolResult] = []
        execution_history: list[dict[str, Any]] = []

        self.events.publish(Event(type=EventType.TASK_STARTED, task_id=task.id))
        transition_task(task, TaskState.RUNNING)
        self.store.save_task(task)

        if not task.plan or not task.plan.steps:
            self.events.publish(Event(type=EventType.AGENT_THINKING, task_id=task.id))
            semantic_memories = self.vector_store.similarity_search(task.command, top_k=5)
            task.plan = self.planner.plan(
                task.command,
                self.tools.definitions(),
                self.conversation.recent(),
                semantic_memories=semantic_memories,
            )
            task.state = TaskState.RUNNING
            self.events.publish(Event(type=EventType.TASK_PLANNED, task_id=task.id, payload={"steps": len(task.plan.steps)}))
            self.events.publish(Event(type=EventType.PLAN_CREATED, task_id=task.id, payload={"steps": len(task.plan.steps)}))
            self.store.save_task(task)

        self.working.values.clear()
        task_context: dict[str, Any] = {}
        completed_step_ids: set[str] = set()
        failed_step_ids: set[str] = set()


        step_idx = 0
        while step_idx < len(task.plan.steps):
            # Check total task duration timeout
            if (time.time() - start_time) > task.timeout_seconds:
                return self._handle_task_timeout(task, results)

            # Check if task was paused or cancelled externally
            if task.state == TaskState.PAUSED:
                self.events.publish(Event(type=EventType.TASK_PAUSED, task_id=task.id))
                return ExecutionResult(task=task, tool_results=results)

            if task.state == TaskState.CANCELLED:
                self._cleanup_task_processes(task)
                self.events.publish(Event(type=EventType.TASK_CANCELLED, task_id=task.id))
                return ExecutionResult(task=task, tool_results=results)

            step = task.plan.steps[step_idx]
            task.current_step = step_idx
            step.sequence = step_idx + 1

            # 1. Dependency Validation
            if any(dep_id in failed_step_ids for dep_id in step.depends_on):
                step.state = StepState.SKIPPED
                step.error = "Skipped: one or more dependent steps failed."
                failed_step_ids.add(step.id)
                self.events.publish(Event(type=EventType.STEP_FAILED, task_id=task.id, payload={"step_id": step.id, "reason": "dependency_failed"}))
                step_idx += 1
                continue

            # 2. Context Resolution & Arguments Preparation
            args = self._resolve_step_arguments(step.arguments, task_context)
            step.arguments = args
            step.started_at = datetime.now(UTC)

            # 3. Tool Lookup & Specialist Tagging
            try:
                tool = self.tools.get(step.tool_name)
            except KeyError:
                step.state = StepState.FAILED
                step.error = f"Tool '{step.tool_name}' not found."
                failed_step_ids.add(step.id)
                task.error = step.error
                transition_task(task, TaskState.FAILED)
                self.store.save_task(task)
                return ExecutionResult(task=task, tool_results=results)

            parsed_args = tool.parse_arguments(args)
            level = tool.permission_for(parsed_args)

            # Assign Specialist Tag
            if not step.agent or step.agent == "general":
                if "browser" in tool.name or "page" in tool.name or "tab" in tool.name:
                    step.agent = "browser"
                elif "command" in tool.name or "powershell" in tool.name or "project" in tool.name or "git" in tool.name or "test" in tool.name:
                    step.agent = "developer"
                else:
                    step.agent = "windows"

            # 4. Permission & User Confirmation Check
            if level in {PermissionLevel.CONFIRMATION_REQUIRED, PermissionLevel.HIGH_RISK, PermissionLevel.BLOCKED}:
                transition_task(task, TaskState.WAITING_FOR_CONFIRMATION)
                step.state = StepState.WAITING_FOR_CONFIRMATION
                self.events.publish(Event(type=EventType.CONFIRMATION_REQUIRED, task_id=task.id, payload={"step_id": step.id, "tool": tool.name, "level": level.value, "arguments": args}))
                self.store.save_task(task)

                authorized = self.permissions.authorize(level, f"run {tool.name} ({level.value})")
                if not authorized:
                    transition_task(task, TaskState.CANCELLED)
                    step.state = StepState.CANCELLED
                    task.summary = f"Cancelled: permission to run {tool.name} was denied."
                    self._cleanup_task_processes(task)
                    self.store.save_task(task)
                    return ExecutionResult(task=task, tool_results=results)
                transition_task(task, TaskState.RUNNING)

            # 5. Execution & Verification Loop with Controlled Retries
            step.state = StepState.RUNNING
            self.events.publish(Event(type=EventType.STEP_STARTED, task_id=task.id, payload={"step_id": step.id, "tool": tool.name, "agent": step.agent}))
            self.events.publish(Event(type=EventType.TOOL_STARTED, task_id=task.id, payload={"tool": tool.name}))

            step_success = False
            last_result: ToolResult | None = None

            while step.attempt_count < min(step.max_attempts, self.max_step_attempts):
                step.attempt_count += 1
                if step.attempt_count > 1:
                    step.state = StepState.RETRYING
                    self.events.publish(Event(type=EventType.STEP_RETRYING, task_id=task.id, payload={"step_id": step.id, "attempt": step.attempt_count}))

                try:
                    last_result = tool.execute(parsed_args)
                    results.append(last_result)

                    self.events.publish(Event(type=EventType.VERIFICATION_STARTED, task_id=task.id, payload={"tool": tool.name}))
                    verification = self.verifier.verify(step, last_result)
                    step.verification = verification

                    if verification["verified"]:
                        step_success = True
                        step.state = StepState.COMPLETED
                        step.completed_at = datetime.now(UTC)
                        step.result = last_result.data
                        completed_step_ids.add(step.id)

                        self.events.publish(Event(type=EventType.TOOL_COMPLETED, task_id=task.id, payload={"tool": tool.name}))
                        self.events.publish(Event(type=EventType.VERIFICATION_COMPLETED, task_id=task.id, payload={"tool": tool.name, "verified": True}))
                        self.events.publish(Event(type=EventType.STEP_COMPLETED, task_id=task.id, payload={"step_id": step.id, "tool": tool.name}))

                        # Store in working memory & context
                        self.working.values["last_tool_result"] = last_result.content
                        if isinstance(last_result.data, dict):
                            task_context.update(last_result.data)
                        break
                    else:
                        failure_type = FailureClassifier.classify(last_result)
                        step.error = verification.get("reason", last_result.content)
                        if not FailureClassifier.is_retriable(failure_type, level):
                            break
                except Exception as exc:
                    failure_type = FailureClassifier.classify(exc)
                    step.error = str(exc)
                    last_result = ToolResult(success=False, content=str(exc), error_code=failure_type.value)
                    results.append(last_result)
                    if not FailureClassifier.is_retriable(failure_type, level):
                        break

            # Record step execution history
            execution_history.append({
                "step": step_idx + 1,
                "tool_name": tool.name,
                "arguments": args,
                "success": step_success,
                "error": step.error,
                "attempt": step.attempt_count,
                "timestamp": datetime.now(UTC).isoformat(),
            })

            # Handle Step Failure & Re-planning
            if not step_success:
                failed_step_ids.add(step.id)
                step.state = StepState.FAILED
                self.events.publish(Event(type=EventType.TOOL_FAILED, task_id=task.id, payload={"tool": tool.name, "error": step.error}))
                self.events.publish(Event(type=EventType.STEP_FAILED, task_id=task.id, payload={"step_id": step.id, "tool": tool.name, "error": step.error}))

                failure_type = FailureClassifier.classify(step.error or "")

                # Attempt Re-planning only for recoverable failures within max replan limit
                if FailureClassifier.is_recoverable(failure_type) and task.replans_count < task.max_replans:
                    replan_success = self._attempt_replan(
                        task, step_idx, step.error or "Step verification failed", execution_history
                    )
                    if replan_success:
                        task.replans_count += 1
                        self.events.publish(Event(type=EventType.TASK_REPLANNED, task_id=task.id, payload={"replan_count": task.replans_count}))
                        continue

                # Unrecoverable Failure or Max Replans Reached
                if task.replans_count >= task.max_replans:
                    task.error = f"Unable to complete task after {task.max_replans} planning attempts."
                else:
                    task.error = step.error or f"Step {step.sequence} ({step.description}) failed."
                transition_task(task, TaskState.FAILED)
                self._cleanup_task_processes(task)
                self.store.save_task(task)
                return ExecutionResult(task=task, tool_results=results)

            step_idx += 1

        # All Steps Completed Successfully
        transition_task(task, TaskState.COMPLETED)
        task.summary = results[-1].content if results else "Task completed with no action required."
        task.result = {"summary": task.summary, "steps_completed": len(completed_step_ids)}
        self.conversation.add(f"assistant: {task.summary}")
        self.events.publish(Event(type=EventType.TASK_COMPLETED, task_id=task.id))
        self._cleanup_task_processes(task)
        self.store.save_task(task)
        return ExecutionResult(task=task, tool_results=results)

    def pause_task(self, task_id: str) -> bool:
        task = self.store.get_task(task_id)
        if not task or task.state not in {TaskState.RUNNING, TaskState.READY}:
            return False
        transition_task(task, TaskState.PAUSED)
        self.store.save_task(task)
        self.events.publish(Event(type=EventType.TASK_PAUSED, task_id=task_id))
        return True

    def resume_task(self, task_id: str) -> ExecutionResult | None:
        task = self.store.get_task(task_id)
        if not task or task.state not in {TaskState.PAUSED, TaskState.WAITING_FOR_USER, TaskState.WAITING_FOR_CONFIRMATION}:
            return None
        transition_task(task, TaskState.RUNNING)
        self.store.save_task(task)
        self.events.publish(Event(type=EventType.TASK_RESUMED, task_id=task_id))
        return self.execute_task(task)

    def cancel_task(self, task_id: str) -> bool:
        task = self.store.get_task(task_id)
        if not task or task.state in {TaskState.COMPLETED, TaskState.FAILED, TaskState.CANCELLED}:
            return False
        transition_task(task, TaskState.CANCELLED)
        task.summary = "Task cancelled by user."
        self._cleanup_task_processes(task)
        self.store.save_task(task)
        self.events.publish(Event(type=EventType.TASK_CANCELLED, task_id=task_id))
        return True

    def _resolve_step_arguments(self, raw_args: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
        resolved = dict(raw_args)
        for k, v in resolved.items():
            if isinstance(v, str):
                if v.startswith("$") and v[1:] in context:
                    resolved[k] = context[v[1:]]
                elif "url" in k and "url" in context and (v == "$url" or not v.startswith("http")):
                    resolved[k] = context["url"]
        return resolved

    def _handle_task_timeout(self, task: Task, results: list[ToolResult]) -> ExecutionResult:
        task.error = f"Task execution timed out after {task.timeout_seconds}s."
        transition_task(task, TaskState.FAILED)
        self._cleanup_task_processes(task)
        self.store.save_task(task)
        self.events.publish(Event(type=EventType.TASK_FAILED, task_id=task.id, payload={"error": task.error}))
        return ExecutionResult(task=task, tool_results=results)

    def _cleanup_task_processes(self, task: Task) -> None:
        procs = self.process_manager.list_processes()
        for p in procs:
            if p.get("owner") == "jarvis":
                self.process_manager.cleanup_process(p["process_id"])


    def _attempt_replan(
        self, task: Task, failed_index: int, error_reason: str, execution_history: list[dict[str, Any]]
    ) -> bool:
        if task.replans_count >= task.max_replans:
            return False
        try:
            revised = self.planner.replan(
                command=task.command,
                available_tools=self.tools.definitions(),
                execution_history=execution_history,
                failure_reason=error_reason,
                conversation_context=self.conversation.recent(),
            )
            if revised and revised.steps and task.plan is not None:
                new_tool_names = [s.tool_name for s in revised.steps]
                remaining_tool_names = [s.tool_name for s in task.plan.steps[failed_index:]]
                if new_tool_names == remaining_tool_names and len(revised.steps) == len(task.plan.steps[failed_index:]):
                    if all(s.arguments == task.plan.steps[failed_index + i].arguments for i, s in enumerate(revised.steps)):
                        return False  # Prevent looping on identical plan & arguments
                task.plan.steps = task.plan.steps[:failed_index] + revised.steps
                return True
        except Exception:
            pass
        return False

