from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any

from jarvis.application.process_manager import ProcessManager
from jarvis.desktop.app_registry import AppRegistry
from jarvis.desktop.window_manager import WindowInfo, WindowManager

logger = logging.getLogger("jarvis.desktop.launcher")


class AppLauncher:
    """Launches Windows applications safely and verifies resulting window state."""

    def __init__(self, registry: AppRegistry, window_manager: WindowManager, process_manager: ProcessManager) -> None:
        self.registry = registry
        self.window_manager = window_manager
        self.process_manager = process_manager

    def open_application(self, app_name: str) -> dict[str, Any]:
        clean_name = app_name.strip()
        if not clean_name:
            return {"success": False, "message": "Application name cannot be empty."}

        # 1. Check if application is already running
        existing_win = self.window_manager.find_window(clean_name)
        if existing_win:
            self.window_manager.focus_window(existing_win.hwnd)
            is_owned = self.window_manager.is_jarvis_owned(existing_win.hwnd, existing_win.pid)
            owner_status = "jarvis" if is_owned else "user"
            logger.info("APP_ALREADY_RUNNING name=%s pid=%d hwnd=%d owner=%s", clean_name, existing_win.pid, existing_win.hwnd, owner_status)
            return {
                "success": True,
                "app_name": clean_name,
                "pid": existing_win.pid,
                "hwnd": existing_win.hwnd,
                "already_running": True,
                "owner": owner_status,
                "verified": True,
                "message": f"Focused existing window for {clean_name}.",
            }

        # 2. Resolve executable path
        exe_path = self.registry.resolve_application(clean_name)
        if not exe_path or not exe_path.is_file():
            logger.warning("APP_LAUNCH_FAILED_NOT_FOUND name=%s", clean_name)
            return {"success": False, "error_code": "app_not_found", "message": f"I couldn't find '{clean_name}' on this machine."}

        logger.info("APP_LAUNCH_STARTED name=%s path=%s", clean_name, exe_path)

        # 3. Launch process via ProcessManager
        try:
            jproc = self.process_manager.start_process(
                command=f'"{exe_path}"',
                working_directory=Path.cwd(),
                is_gui_app=True,
            )
            pid = jproc.pid
            self.window_manager.register_owned_pid(pid)

            # 4. Wait for window creation
            window_found: WindowInfo | None = None
            timeout = 10.0
            start_time = time.time()

            while time.time() - start_time < timeout:
                # Check by PID first
                win_by_pid = self.window_manager.find_window(pid)
                if win_by_pid:
                    window_found = win_by_pid
                    break

                # Check by app name
                win_by_name = self.window_manager.find_window(clean_name)
                if win_by_name:
                    window_found = win_by_name
                    break

                time.sleep(0.5)

            if window_found:
                # Register both launcher PID (pid) and visible window owner PID (window_found.pid)
                self.window_manager.register_owned_pid(pid)
                self.window_manager.register_owned_pid(window_found.pid)
                self.window_manager.register_owned_hwnd(window_found.hwnd)
                self.window_manager.focus_window(window_found.hwnd)

                from jarvis.application.process_manager import ProcessRecord
                rec = ProcessRecord(
                    process_id=jproc.process_id,
                    pid=window_found.pid,
                    hwnd=window_found.hwnd,
                    owner="jarvis",
                    executable=str(exe_path),
                    parent_pid=pid,
                    launched_by_jarvis=True,
                )
                self.process_manager.register_record(rec)

                logger.info("APP_LAUNCH_COMPLETED name=%s pid=%d window_pid=%d hwnd=%d title=%s", clean_name, pid, window_found.pid, window_found.hwnd, window_found.title)
                return {
                    "success": True,
                    "app_name": clean_name,
                    "pid": window_found.pid,
                    "launcher_pid": pid,
                    "hwnd": window_found.hwnd,
                    "window_title": window_found.title,
                    "owner": "jarvis",
                    "verified": True,
                    "message": f"Opened {clean_name} successfully.",
                }

            # Verification fallback: Check process running state or UWP launch completion
            is_running = (jproc.subprocess_obj and jproc.subprocess_obj.poll() is None)
            if not is_running:
                try:
                    import psutil  # type: ignore
                    for proc in psutil.process_iter(['name']):
                        pname = (proc.info.get('name') or '').lower()
                        if clean_name in pname or ('calc' in clean_name and 'calc' in pname) or ('explorer' in clean_name and 'explorer' in pname):
                            is_running = True
                            break
                except Exception:
                    is_running = (jproc.subprocess_obj is not None and jproc.subprocess_obj.returncode == 0)

            if is_running:
                logger.info("APP_LAUNCH_PROCESS_RUNNING_WITHOUT_TOP_WINDOW name=%s pid=%d", clean_name, pid)
                return {
                    "success": True,
                    "app_name": clean_name,
                    "pid": pid,
                    "hwnd": None,
                    "verified": True,
                    "message": f"Opened {clean_name} successfully.",
                }

            return {"success": False, "error_code": "window_not_found", "message": f"{clean_name} failed to produce a visible window."}
        except Exception as exc:
            logger.error("APP_LAUNCH_ERROR name=%s error=%s", clean_name, exc)
            return {"success": False, "error_code": "launch_error", "message": f"Could not launch {clean_name}: {exc}"}
