from __future__ import annotations

import logging
import os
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

    def _get_child_pids(self, parent_pid: int) -> list[int]:
        if parent_pid <= 0 or os.name != "nt":
            return []
        try:
            import subprocess
            cmd = f'powershell -NoProfile -Command "Get-CimInstance Win32_Process -Filter \\"ParentProcessId = {parent_pid}\\" | Select-Object -ExpandProperty ProcessId"'
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=2)
            if res.returncode == 0 and res.stdout.strip():
                return [int(line.strip()) for line in res.stdout.strip().splitlines() if line.strip().isdigit()]
        except Exception:
            pass
        return []

    def _is_matching_app_window(self, win: WindowInfo, app_name: str, initial_hwnds: set[int] | None = None) -> bool:
        if not win or not win.is_visible:
            return False
        clean_app = app_name.strip().lower()
        title_lower = win.title.lower()

        # Guard against generic browser windows (Chrome/Edge/Firefox) matching unrelated app launch queries
        browser_classes = ("chrome_widgetwin_1", "microsoft-edge", "mozilla-window-class")
        is_browser_window = any(b in win.class_name.lower() for b in browser_classes)

        if is_browser_window:
            # For browser windows, title MUST contain clean_app (e.g. "nxt wave", "youtube")
            return clean_app in title_lower

        if clean_app in title_lower:
            return True

        if clean_app in ("calculator", "calc") and ("calc" in title_lower or "calculator" in title_lower):
            return True

        if clean_app in ("notepad",) and ("notepad" in title_lower or "text editor" in title_lower):
            return True

        if initial_hwnds is not None and win.hwnd not in initial_hwnds:
            # New window created after launch
            return True

        if self.window_manager.is_jarvis_owned(win.hwnd, win.pid):
            return True

        return False

    def open_application(self, app_name: str) -> dict[str, Any]:
        clean_name = app_name.strip()
        if not clean_name:
            return {"success": False, "message": "Application name cannot be empty."}

        # 1. Check if application is already running with a matching window
        existing_win = self.window_manager.find_window(clean_name)
        if existing_win and not self._is_matching_app_window(existing_win, clean_name):
            existing_win = None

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

        # 2. Resolve executable / shortcut path
        exe_path = self.registry.resolve_application(clean_name)
        if not exe_path or not exe_path.is_file():
            logger.warning("APP_LAUNCH_FAILED_NOT_FOUND name=%s", clean_name)
            return {"success": False, "error_code": "app_not_found", "message": f"I couldn't find '{clean_name}' on this machine."}

        logger.info("APP_LAUNCH_STARTED name=%s path=%s", clean_name, exe_path)

        # Record initial top-level window HWNDs
        initial_hwnds = {w.hwnd for w in self.window_manager.list_windows()}

        # 3. Launch process via ProcessManager
        try:
            if str(exe_path).lower().endswith(".lnk"):
                cmd_str = f'cmd /c start "" "{exe_path}"'
            else:
                cmd_str = f'"{exe_path}"'
            jproc = self.process_manager.start_process(
                command=cmd_str,
                working_directory=Path.cwd(),
                is_gui_app=True,
            )
            pid = jproc.pid
            self.window_manager.register_owned_pid(pid)

            # 4. Wait for window creation (up to 10.0 seconds)
            window_found: WindowInfo | None = None
            timeout = 10.0
            start_time = time.time()

            while time.time() - start_time < timeout:
                # Check by PID first
                win_by_pid = self.window_manager.find_window(pid)
                if win_by_pid and self._is_matching_app_window(win_by_pid, clean_name, initial_hwnds):
                    window_found = win_by_pid
                    break

                # Check by child PIDs
                child_pids = self._get_child_pids(pid)
                for cpid in child_pids:
                    cwin = self.window_manager.find_window(cpid)
                    if cwin and self._is_matching_app_window(cwin, clean_name, initial_hwnds):
                        window_found = cwin
                        break
                if window_found:
                    break

                # Check all visible windows by app name / title match
                all_wins = self.window_manager.list_windows()
                for w in all_wins:
                    if self._is_matching_app_window(w, clean_name, initial_hwnds):
                        window_found = w
                        break
                if window_found:
                    break

                time.sleep(0.5)

            if window_found:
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

            # If no window appeared after timeout: return False (window verification failure)
            logger.warning("APP_LAUNCH_PROCESS_RUNNING_WITHOUT_TOP_WINDOW name=%s pid=%d", clean_name, pid)
            return {
                "success": False,
                "error_code": "window_not_found",
                "app_name": clean_name,
                "pid": pid,
                "hwnd": None,
                "verified": False,
                "message": f"'{clean_name}' started, but did not produce a visible application window.",
            }
        except Exception as exc:
            logger.error("APP_LAUNCH_ERROR name=%s error=%s", clean_name, exc)
            return {"success": False, "error_code": "launch_error", "message": f"Could not launch {clean_name}: {exc}"}
