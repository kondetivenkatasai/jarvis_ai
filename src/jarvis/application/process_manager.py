from __future__ import annotations

import logging
import os
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

logger = logging.getLogger("jarvis.process_manager")


@dataclass
class ProcessRecord:
    process_id: str
    pid: int
    hwnd: int | None = None
    owner: str = "jarvis"
    executable: str = ""
    parent_pid: int | None = None
    launched_by_jarvis: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "process_id": self.process_id,
            "pid": self.pid,
            "hwnd": self.hwnd,
            "owner": self.owner,
            "executable": self.executable,
            "parent_pid": self.parent_pid,
            "launched_by_jarvis": self.launched_by_jarvis,
        }


@dataclass
class JarvisProcess:
    process_id: str
    command: str
    working_directory: str
    pid: int
    start_time: str
    status: str = "running"
    owner: str = "jarvis"
    is_gui_app: bool = False
    subprocess_obj: subprocess.Popen[Any] | None = None
    log_path: Path | None = None
    log_file_handle: Any | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "process_id": self.process_id,
            "command": self.command,
            "working_directory": self.working_directory,
            "pid": self.pid,
            "start_time": self.start_time,
            "status": self.status,
            "owner": self.owner,
            "is_gui_app": self.is_gui_app,
            "log_path": str(self.log_path) if self.log_path else None,
        }


class ProcessManager:
    """Tracks and manages long-running processes started strictly by Jarvis."""

    _instance: ProcessManager | None = None

    def __new__(cls) -> ProcessManager:
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._processes = {}
            cls._instance._records = {}
        return cls._instance

    def __init__(self) -> None:
        if not hasattr(self, "_processes"):
            self._processes: dict[str, JarvisProcess] = {}
        if not hasattr(self, "_records"):
            self._records: dict[str, ProcessRecord] = {}

    def register_record(self, record: ProcessRecord) -> None:
        self._records[record.process_id] = record
        logger.info("REGISTERED_PROCESS_RECORD pid=%d hwnd=%s owner=%s executable=%s", record.pid, record.hwnd, record.owner, record.executable)

    def get_record(self, pid_or_id: int | str) -> ProcessRecord | None:
        if isinstance(pid_or_id, str):
            return self._records.get(pid_or_id)
        for rec in self._records.values():
            if rec.pid == pid_or_id or rec.parent_pid == pid_or_id:
                return rec
        return None

    def list_records(self) -> list[ProcessRecord]:
        return list(self._records.values())

    def start_process(
        self,
        command: str,
        working_directory: Path,
        log_path: Path | None = None,
        env: dict[str, str] | None = None,
        is_gui_app: bool = False,
    ) -> JarvisProcess:
        proc_id = str(uuid4())
        work_dir = working_directory.resolve()

        log_file = None
        if log_path:
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_file = open(log_path, "a", encoding="utf-8")

        proc = subprocess.Popen(
            command,
            cwd=work_dir,
            shell=True,
            stdout=log_file or subprocess.PIPE,
            stderr=log_file or subprocess.STDOUT,
            text=True,
            env=env,
        )

        jproc = JarvisProcess(
            process_id=proc_id,
            command=command,
            working_directory=str(work_dir),
            pid=proc.pid,
            start_time=datetime.now(UTC).isoformat(),
            status="running",
            owner="jarvis",
            is_gui_app=is_gui_app,
            subprocess_obj=proc,
            log_path=log_path,
            log_file_handle=log_file,
        )

        self._processes[proc_id] = jproc
        rec = ProcessRecord(
            process_id=proc_id,
            pid=proc.pid,
            hwnd=None,
            owner="jarvis",
            executable=command,
            parent_pid=None,
            launched_by_jarvis=True,
        )
        self._records[proc_id] = rec
        logger.info("PROCESS_STARTED id=%s pid=%d command=%s", proc_id, proc.pid, command)
        return jproc

    def list_processes(self) -> list[dict[str, Any]]:
        result = []
        for jproc in list(self._processes.values()):
            if jproc.subprocess_obj:
                poll = jproc.subprocess_obj.poll()
                if poll is not None:
                    jproc.status = "stopped" if poll == 0 else f"failed (code {poll})"
            result.append(jproc.to_dict())
        return result

    def get_process(self, process_id: str) -> JarvisProcess | None:
        return self._processes.get(process_id)

    def stop_process(self, process_id: str) -> dict[str, Any]:
        jproc = self._processes.get(process_id)
        if not jproc:
            return {"stopped": False, "message": f"No process found with ID {process_id}."}

        if jproc.owner != "jarvis":
            return {"stopped": False, "message": "Permission denied: Jarvis may only stop processes it started."}

        return self.cleanup_process(process_id)

    def cleanup_process(self, process_id: str, reason: str = "task_cleanup") -> dict[str, Any]:
        """Safely terminates subprocess, waits for exit, closes std/log file handles, and removes process from registry."""
        jproc = self._processes.get(process_id)
        rec = self._records.get(process_id)

        if not jproc and not rec:
            return {"stopped": False, "message": f"Process {process_id} is not tracked or already cleaned up."}

        owner = jproc.owner if jproc else (rec.owner if rec else "user")
        pid = jproc.pid if jproc else (rec.pid if rec else 0)
        cmd = jproc.command if jproc else (rec.executable if rec else process_id)

        if owner != "jarvis":
            logger.info("PROCESS_CLEANUP_SKIPPED pid=%d owner=%s reason=user_owned", pid, owner)
            return {"stopped": False, "message": "Permission denied: Jarvis may only stop processes it started."}

        if not jproc:
            return {"stopped": False, "message": f"Process {process_id} is not tracked or already cleaned up."}

        logger.info("PROCESS_CLEANUP_REQUESTED pid=%d process=%s owner=%s reason=%s", pid, cmd, owner, reason)


        # 1. Terminate & Wait for Subprocess
        if jproc and jproc.subprocess_obj:
            proc = jproc.subprocess_obj
            if proc.poll() is None:
                try:
                    if os.name == "nt" and not jproc.is_gui_app:
                        try:
                            subprocess.run(
                                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                                capture_output=True,
                                check=False,
                            )
                        except Exception:
                            proc.terminate()
                    else:
                        proc.terminate()

                    try:
                        proc.wait(timeout=3.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=2.0)
                except Exception as exc:
                    logger.warning("Error terminating process %s: %s", process_id, exc)

            # 2. Close subprocess stdin / stdout / stderr pipes if open
            if proc.stdin:
                try:
                    if not getattr(proc.stdin, "closed", True):
                        proc.stdin.close()
                except Exception:
                    pass
            if proc.stdout:
                try:
                    if not getattr(proc.stdout, "closed", True):
                        proc.stdout.close()
                except Exception:
                    pass
            if proc.stderr:
                try:
                    if not getattr(proc.stderr, "closed", True):
                        proc.stderr.close()
                except Exception:
                    pass

        # 3. Explicitly close log file handle
        if jproc and jproc.log_file_handle:
            try:
                if not getattr(jproc.log_file_handle, "closed", True):
                    jproc.log_file_handle.close()
            except Exception as exc:
                logger.warning("Error closing log handle for process %s: %s", process_id, exc)
            jproc.log_file_handle = None

        if jproc:
            jproc.status = "stopped"
            jproc.subprocess_obj = None

        # 4. Remove from active running processes registry
        self._processes.pop(process_id, None)
        if process_id in self._records:
            self._records[process_id].hwnd = None

        logger.info("PROCESS_CLEANED id=%s pid=%d", process_id, pid)
        return {"stopped": True, "process_id": process_id, "pid": pid, "message": f"Process {process_id} terminated and handles closed."}

    def cleanup_all(self) -> list[dict[str, Any]]:
        """Stops and cleans up non-GUI background processes owned by Jarvis."""
        results = []
        pids = list(self._processes.keys())
        for pid in pids:
            jproc = self._processes.get(pid)
            if jproc and jproc.owner == "jarvis":
                cmd_lower = (jproc.command or "").lower()
                is_known_gui = any(app in cmd_lower for app in ["calc", "chrome", "notepad", "explorer", "code"])
                if not jproc.is_gui_app and not is_known_gui:
                    results.append(self.cleanup_process(pid))
        return results

    def reset_singleton(self) -> None:
        """Resets registry singleton after cleaning up all active processes."""
        self.cleanup_all()
        self._processes.clear()
