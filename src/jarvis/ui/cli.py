from __future__ import annotations

import argparse
from typing import Any

from jarvis.application.factory import create_persistent_state, create_runtime
from jarvis.application.history import PersistentAssistantState
from jarvis.config import Settings
from jarvis.domain.models import Task
from jarvis.observability.logging import configure_logging
from jarvis.security.confirmation import confirm_action


def _confirm(message: str) -> bool:
    return confirm_action(message)


def main() -> None:
    import sys
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass

    parser = argparse.ArgumentParser(description="Jarvis — safe local AI assistant")
    parser.add_argument("command", nargs="*", help="Command to run; omit for interactive mode")
    parser.add_argument("-v", "--verbose", action="store_true", default=False, help="Enable verbose logging")
    parser.add_argument("--tasks", action="store_true", help="Show recent persisted tasks")
    parser.add_argument("--voice", action="store_true", help="Start push-to-talk voice interface mode")
    parser.add_argument("--gui", action="store_true", help="Launch Jarvis Dual-Interface Desktop AI App (GUI + Voice)")
    parser.add_argument("--once", action="store_true", help="Execute single voice command and exit (used with --voice)")
    parser.add_argument("--check", action="store_true", help="Perform voice system health check (used with --voice)")
    parser.add_argument("--diagnose", action="store_true", help="Perform voice system diagnostics (used with --voice)")
    parser.add_argument("--memory", nargs="*", help="Inspect, search, forget, or clear stored memories")
    args = parser.parse_args()
    configure_logging(args.verbose)
    settings = Settings()

    if args.gui:
        from jarvis.ui.gui import launch_desktop_gui
        launch_desktop_gui(settings)
        return

    runtime = create_runtime(settings, _confirm)
    try:
        state = create_persistent_state(runtime)

        if args.memory is not None:
            _handle_memory_cli(args.memory, runtime)
            return

        if args.voice:
            if getattr(args, "diagnose", False):
                from jarvis.voice.health import print_voice_diagnostics
                print_voice_diagnostics(settings)
                return

            if args.check:
                from jarvis.voice.health import print_voice_health_report
                print_voice_health_report(settings)
                return

            from jarvis.voice.controller import VoiceController
            controller = VoiceController(runtime, settings)
            if args.once:
                controller.run_once()
            else:
                controller.run_loop()
            return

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
    finally:
        runtime.shutdown()


def _print_result(result: object) -> None:
    task = getattr(result, "task", None)
    if not task:
        print(f"[{getattr(result, 'state', 'unknown')}] {result}")
        return

    state_str = task.state.value if hasattr(task.state, "value") else str(task.state)

    if task.plan and task.plan.steps and len(task.plan.steps) > 1:
        print("\n--- Autonomous Task ---")
        print(f"\nGoal:\n{task.command}\n")
        print("Plan:")
        for idx, step in enumerate(task.plan.steps, start=1):
            print(f"{idx}. {step.description}")
        print("\nProgress:")
        for step in task.plan.steps:
            st = step.state.value if hasattr(step.state, "value") else str(step.state)
            print(f"[{st}] {step.description}")
        print("------------------------------------------")

    if state_str == "completed":
        display_text = task.summary if (task.summary is not None and task.summary != "") else "Autonomous task completed."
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


def _handle_memory_cli(args: list[str], runtime: Any) -> None:
    mem_mgr = getattr(runtime, "memory_manager", None)
    if not mem_mgr:
        print("Memory manager unavailable.")
        return

    if not args:
        records = mem_mgr.list_memories()
        if not records:
            print("No stored memories found.")
            return
        print("\n=== JARVIS MEMORY ===\n")
        for idx, rec in enumerate(records, 1):
            print(f"{idx}. [{rec.type.value}]")
            print(f"   {rec.key}: {rec.value}\n")
        return

    subcmd = args[0].lower()
    rest = " ".join(args[1:]).strip()

    if subcmd == "search":
        results = mem_mgr.search(rest, top_k=10)
        if not results:
            print(f"No memories matching '{rest}'.")
            return
        print(f"\n=== MEMORY SEARCH RESULTS FOR '{rest}' ===\n")
        for rec, score in results:
            print(f"• [{rec.type.value}] {rec.key}: {rec.value} (relevance score: {score})")
        print()

    elif subcmd == "forget":
        if not rest:
            print("Usage: jarvis --memory forget <key_or_id>")
            return
        if mem_mgr.forget(rest):
            print(f"Forgotten memory '{rest}'.")
        else:
            print(f"No memory found matching '{rest}'.")

    elif subcmd == "clear":
        count = mem_mgr.clear_all()
        print(f"Cleared {count} memory record(s).")
    else:
        print("Unknown --memory subcommand. Use: jarvis --memory [search|forget|clear]")


if __name__ == "__main__":
    main()
