from __future__ import annotations

import os
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from jarvis.config import Settings
from jarvis.domain.models import PermissionLevel, ToolResult
from jarvis.observability.audit import log_audit_event
from jarvis.security.command_validator import CommandValidator
from jarvis.tools.base import Tool


class ExecuteCommandInput(BaseModel):
    command: str = Field(min_length=1, max_length=5000)
    working_directory: str | None = Field(default=None, description="Directory path to execute command in")
    timeout: int | None = Field(default=None, description="Timeout in milliseconds")
    shell: str = Field(default="powershell", description="powershell or cmd")


class ExecutePowerShellInput(BaseModel):
    command: str = Field(min_length=1, max_length=5000)
    working_directory: str | None = Field(default=None, description="Directory path to execute command in")
    timeout: int | None = Field(default=None, description="Timeout in milliseconds")


class BaseTerminalTool(Tool[Any]):
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.workspace_root = settings.resolved_workspace_root

    def resolve_work_dir(self, raw_dir: str | None) -> Path:
        if not raw_dir or raw_dir.strip() == ".":
            return self.workspace_root
        target = Path(raw_dir.strip())
        if not target.is_absolute():
            target = (self.workspace_root / target).resolve()
        else:
            target = target.resolve()

        if not target.is_dir():
            raise ValueError(f"Working directory '{target}' does not exist.")
        return target


class ExecuteCommandTool(BaseTerminalTool):
    name = "execute_command"
    description = "Execute a terminal command safely with structured return data."
    input_model = ExecuteCommandInput
    permission_level = PermissionLevel.SAFE
    aliases = ["terminal_execute"]


    def permission_for(self, arguments: ExecuteCommandInput) -> PermissionLevel:
        return CommandValidator.classify(arguments.command)

    def execute(self, arguments: ExecuteCommandInput) -> ToolResult:
        log_audit_event("COMMAND_REQUESTED", {"command": arguments.command, "shell": arguments.shell})
        level = self.permission_for(arguments)
        log_audit_event("COMMAND_CLASSIFIED", {"command": arguments.command, "level": level})

        try:
            work_dir = self.resolve_work_dir(arguments.working_directory)
        except ValueError as exc:
            return ToolResult(
                success=False,
                content=str(exc),
                error_code="invalid_directory",
                data={"error_type": "INVALID_DIRECTORY", "message": str(exc)},
            )

        timeout_ms = arguments.timeout or self.settings.command_timeout
        timeout_sec = max(1, timeout_ms // 1000)

        cmd = arguments.command
        ps_indicators = ("$", "get-", "set-", "new-", "remove-", "start-", "stop-", "-path", "-destination", "-filter")
        exec_args: list[str] | str
        if arguments.shell.lower() == "powershell" and os.name == "nt" and any(ind in cmd.lower() for ind in ps_indicators):
            exec_args = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", cmd]
        else:
            exec_args = cmd

        log_audit_event("COMMAND_STARTED", {"command": cmd, "work_dir": str(work_dir)})
        start_time = time.perf_counter()

        proc = None
        try:
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            proc = subprocess.Popen(
                exec_args,
                cwd=work_dir,
                shell=isinstance(exec_args, str),
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                stdin=subprocess.DEVNULL,
                creationflags=creationflags,
            )

            try:
                stdout, stderr = proc.communicate(timeout=timeout_sec)
            except subprocess.TimeoutExpired as exc:
                if os.name == "nt":
                    try:
                        subprocess.run(
                            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                            capture_output=True,
                            check=False,
                        )
                    except Exception:
                        proc.kill()
                else:
                    proc.kill()

                try:
                    proc.wait(timeout=2.0)
                except Exception:
                    pass

                partial_out = (exc.stdout or "").decode() if isinstance(exc.stdout, bytes) else (exc.stdout or "")
                partial_err = (exc.stderr or "").decode() if isinstance(exc.stderr, bytes) else (exc.stderr or "")

                duration_ms = int((time.perf_counter() - start_time) * 1000)
                log_audit_event("COMMAND_FAILED", {"command": cmd, "error": "timeout"})
                return ToolResult(
                    success=False,
                    content=f"Command timed out after {timeout_sec}s.",
                    error_code="timeout",
                    data={
                        "success": False,
                        "exit_code": -1,
                        "stdout": partial_out,
                        "stderr": partial_err or "Command timed out",
                        "duration_ms": duration_ms,
                        "working_directory": str(work_dir),
                    },
                )
            finally:
                if proc and proc.stdout:
                    try:
                        proc.stdout.close()
                    except Exception:
                        pass
                if proc and proc.stderr:
                    try:
                        proc.stderr.close()
                    except Exception:
                        pass

            duration_ms = int((time.perf_counter() - start_time) * 1000)
            stdout = stdout or ""
            stderr = stderr or ""

            max_len = self.settings.max_stdout
            truncated_stdout = stdout[:max_len]
            truncated_stderr = stderr[:max_len]

            log_file_path = None
            if len(stdout) > max_len or len(stderr) > max_len:
                logs_dir = self.settings.resolved_data_dir / "logs"
                logs_dir.mkdir(parents=True, exist_ok=True)
                log_file_path = logs_dir / f"cmd_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}_{uuid4().hex[:6]}.log"
                log_file_path.write_text(f"--- STDOUT ---\n{stdout}\n--- STDERR ---\n{stderr}", encoding="utf-8")

            success = proc.returncode == 0
            event_type = "COMMAND_COMPLETED" if success else "COMMAND_FAILED"
            log_audit_event(event_type, {"command": cmd, "exit_code": proc.returncode, "duration_ms": duration_ms})

            output_summary = truncated_stdout.strip() or truncated_stderr.strip() or f"(exit code {proc.returncode})"
            data_result = {
                "success": success,
                "exit_code": proc.returncode,
                "stdout": truncated_stdout,
                "stderr": truncated_stderr,
                "duration_ms": duration_ms,
                "working_directory": str(work_dir),
                "full_log_path": str(log_file_path) if log_file_path else None,
            }

            return ToolResult(
                success=success,
                content=output_summary,
                data=data_result,
                error_code=None if success else "command_failed",
            )
        except Exception as exc:
            log_audit_event("COMMAND_FAILED", {"command": cmd, "error": str(exc)})
            return ToolResult(
                success=False,
                content=f"Could not execute command: {exc}",
                error_code="execution_error",
                data={"error_type": "EXECUTION_ERROR", "message": str(exc)},
            )


class ExecutePowerShellTool(BaseTerminalTool):
    name = "execute_powershell"
    description = "Execute a PowerShell command through controlled subprocess validation."
    input_model = ExecutePowerShellInput
    permission_level = PermissionLevel.SAFE

    def permission_for(self, arguments: ExecutePowerShellInput) -> PermissionLevel:
        return CommandValidator.classify(arguments.command)

    def execute(self, arguments: ExecutePowerShellInput) -> ToolResult:
        exec_tool = ExecuteCommandTool(self.settings)
        cmd_args = ExecuteCommandInput(
            command=arguments.command,
            working_directory=arguments.working_directory,
            timeout=arguments.timeout,
            shell="powershell",
        )
        return exec_tool.execute(cmd_args)
