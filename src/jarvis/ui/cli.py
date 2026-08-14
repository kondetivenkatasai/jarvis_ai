from __future__ import annotations

import argparse

from jarvis.application.factory import create_persistent_state, create_runtime
from jarvis.application.history import PersistentAssistantState
from jarvis.config import Settings
from jarvis.domain.models import Task
from jarvis.observability.logging import configure_logging


def _confirm(message: str) -> bool:
    try:
        return input(message).strip().lower() in {"y", "yes"}
    except (EOFError, KeyboardInterrupt):
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="Jarvis — safe local AI assistant")
    parser.add_argument("command", nargs="*", help="Command to run; omit for interactive mode")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--tasks", action="store_true", help="Show recent persisted tasks")
    args = parser.parse_args()
    configure_logging(args.verbose)
    runtime = create_runtime(Settings(), _confirm)
    state = create_persistent_state(runtime)
    if args.tasks:
        _print_tasks(state.recent_tasks())
        return
    if args.command:
        cmd = " ".join(args.command)
        if cmd.startswith(":"):
            _handle_state_command(cmd, state)
        else:
            _print_result(runtime.run(cmd))
        return
    print("Jarvis ready. Type ':help' for assistant-state commands or 'exit' to quit.")
    while True:
        try:
            command = input("jarvis> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return
        if command.lower() in {"exit", "quit"}:
            return
        if command:
            if command.startswith(":"):
                _handle_state_command(command, state)
            else:
                _print_result(runtime.run(command))


def _print_result(result: object) -> None:
    task = getattr(result, "task", None)
    if not task:
        print(f"[{getattr(result, 'state', 'unknown')}] {result}")
        return

    state_str = task.state.value if hasattr(task.state, "value") else str(task.state)

    if task.plan and task.plan.steps and len(task.plan.steps) > 1:
        print(f"--- Task Execution Plan ({len(task.plan.steps)} steps) ---")
        for step in task.plan.steps:
            st = step.state.value if hasattr(step.state, "value") else str(step.state)
            print(f"  [{st}] Step {step.sequence}: {step.description} ({step.agent}/{step.tool_name})")
        print("------------------------------------------")

    if state_str == "completed":
        display_text = task.summary if (task.summary is not None and task.summary != "") else "(empty file)"
    elif state_str in {"cancelled", "paused"}:
        display_text = task.summary or task.error or f"Task {state_str}"
    else:
        display_text = task.error or (task.summary if task.summary else "Task failed")
    print(f"[{state_str}] {display_text}")


def _handle_state_command(command: str, state: PersistentAssistantState) -> None:
    """CLI-only commands for Phase 2 persistence; agent commands remain tool-driven."""
    action, _, argument = command[1:].partition(" ")
    try:
        if action == "help":
            print(":remember key :: value | :recall key | :memories query | :forget key | :tasks | :task ID")
        elif action == "remember" and "::" in argument:
            key, value = argument.split("::", 1)
            state.remember(key, value.strip())
            print(f"Remembered '{key.strip()}'.")
        elif action == "recall":
            recalled_value = state.recall(argument)
            print(recalled_value if recalled_value is not None else "No memory found.")
        elif action == "memories":
            matches = state.search_memories(argument)
            print("\n".join(f"{key}: {value}" for key, value in matches) or "No matching memories.")
        elif action == "forget":
            print("Forgotten." if state.forget(argument) else "No memory found.")
        elif action == "tasks":
            _print_tasks(state.recent_tasks())
        elif action == "task":
            task = state.task(argument)
            print(task.model_dump_json(indent=2) if task else "No task found.")
        else:
            print("Invalid state command. Type ':help'.")
    except ValueError as exc:
        print(f"Invalid state command: {exc}")


def _print_tasks(tasks: list[Task]) -> None:
    items = tasks
    if not items:
        print("No persisted tasks.")
        return
    for task in items:
        print(f"{task.id}  [{task.state}]  {task.command}")


if __name__ == "__main__":
    main()
