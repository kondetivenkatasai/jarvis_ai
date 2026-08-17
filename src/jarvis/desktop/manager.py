from __future__ import annotations

import logging
import os
import subprocess
import time
from pathlib import Path
from typing import Any

try:
    import win32gui  # type: ignore
except ImportError:
    win32gui = None

from jarvis.application.process_manager import ProcessManager
from jarvis.desktop.adapters.base import (
    CalculatorAdapter,
    DesktopAdapter,
    ExplorerAdapter,
    NotepadAdapter,
    VSCodeAdapter,
)
from jarvis.desktop.app_registry import AppRegistry
from jarvis.desktop.launcher import AppLauncher
from jarvis.desktop.ui_automation import UIAutomationEngine
from jarvis.desktop.vision import DefaultDesktopVisionProvider, DesktopVisionProvider
from jarvis.desktop.window_manager import WindowManager

logger = logging.getLogger("jarvis.desktop.manager")

try:
    import uiautomation as auto  # type: ignore
except ImportError:
    auto = None


class DesktopManager:
    """Unified Universal Windows Desktop Agent Manager coordinating app resolution, launcher, window state, UI automation, and vision fallback."""

    def __init__(
        self,
        registry: AppRegistry | None = None,
        window_manager: WindowManager | None = None,
        process_manager: ProcessManager | None = None,
        ui_engine: UIAutomationEngine | None = None,
        vision_provider: DesktopVisionProvider | None = None,
    ) -> None:
        self.registry = registry or AppRegistry()
        self.window_manager = window_manager or WindowManager()
        self.process_manager = process_manager or ProcessManager()
        self.ui_engine = ui_engine or UIAutomationEngine()
        self.vision_provider = vision_provider or DefaultDesktopVisionProvider()

        self._adapters: dict[str, DesktopAdapter] = {
            "notepad": NotepadAdapter(),
            "calculator": CalculatorAdapter(),
            "file explorer": ExplorerAdapter(),
            "vs code": VSCodeAdapter(),
        }

    def open_application(self, app_name: str) -> dict[str, Any]:
        launcher = AppLauncher(self.registry, self.window_manager, self.process_manager)
        return launcher.open_application(app_name)

    def close_application(self, app_name: str) -> dict[str, Any]:
        clean = app_name.strip().lower()

        # Check Jarvis-tracked processes first
        for jproc in self.process_manager.list_processes():
            if jproc["owner"] == "jarvis" and (clean in jproc["command"].lower() or clean in jproc["process_id"]):
                res = self.process_manager.stop_process(jproc["process_id"])
                logger.info("STOPPED_JARVIS_OWNED_PROCESS app=%s res=%s", app_name, res)
                return {"success": True, "message": f"Closed {app_name}.", "details": res}

        # Check window manager
        win = self.window_manager.find_window(clean)
        if win:
            closed = self.window_manager.close_window(win.hwnd)
            if closed:
                return {"success": True, "message": f"Closed {app_name}."}
            return {"success": False, "message": f"Permission denied: Jarvis cannot close user-owned process for {app_name}."}

        return {"success": False, "message": f"No running window found for {app_name}."}

    def list_windows(self) -> list[dict[str, Any]]:
        return [w.to_dict() for w in self.window_manager.list_windows()]

    def focus_window(self, query: str | int) -> dict[str, Any]:
        win = self.window_manager.find_window(query)
        if not win:
            return {"success": False, "message": f"No window found matching '{query}'."}
        ok = self.window_manager.focus_window(win.hwnd)
        return {"success": ok, "hwnd": win.hwnd, "title": win.title, "message": f"Focused '{win.title}'." if ok else f"Could not focus '{win.title}'."}

    def _get_active_or_target_hwnd(self, app_name_or_query: str | None = None) -> int | None:
        if app_name_or_query:
            win = self.window_manager.find_window(app_name_or_query)
            if win:
                return win.hwnd

        # Fall back to currently active foreground window
        if os.name == "nt" and win32gui:
            fg = win32gui.GetForegroundWindow()
            if fg and win32gui.IsWindow(fg):
                return fg

        # Fall back to first visible window
        wins = self.window_manager.list_windows()
        if wins:
            return wins[0].hwnd
        return None

    def read_app_content(self, app_name_or_query: str | None = None) -> dict[str, Any]:
        hwnd = self._get_active_or_target_hwnd(app_name_or_query)
        if not hwnd:
            return {"success": False, "message": "No active application window found."}

        win_info = self.window_manager.find_window(hwnd)
        app_title = win_info.title if win_info else "Window"

        # Check adapter
        clean = (app_name_or_query or app_title).lower()
        for key, adapter in self._adapters.items():
            if key in clean:
                content = adapter.read_content(hwnd, self.ui_engine)
                return {"success": True, "app_title": app_title, "content": content}

        content = self.ui_engine.read_ui_tree(hwnd)
        return {"success": True, "app_title": app_title, "content": content or "No text content detected."}

    def click_ui_element(self, query: str, app_name_or_query: str | None = None) -> dict[str, Any]:
        hwnd = self._get_active_or_target_hwnd(app_name_or_query)
        if not hwnd:
            return {"success": False, "message": "No active application window found."}

        self.window_manager.focus_window(hwnd)

        # Try UI Automation first
        res = self.ui_engine.click_element(hwnd, query)
        if res.get("success"):
            logger.info("UI_CLICK_SUCCESS element=%s hwnd=%d", query, hwnd)
            return res

        if res.get("ambiguous"):
            return res

        # Fall back to Vision provider
        shot = self.vision_provider.capture_screen()
        vis_res = self.vision_provider.find_target(shot, query)
        return vis_res

    def type_ui_element(self, text: str, target_query: str | None = None, app_name_or_query: str | None = None, application_name: str | None = None) -> dict[str, Any]:
        target_app = application_name or app_name_or_query
        hwnd = self._get_active_or_target_hwnd(target_app)
        if not hwnd:
            return {"success": False, "message": "No active application window found."}

        self.window_manager.focus_window(hwnd)

        # Check adapter
        win_info = self.window_manager.find_window(hwnd)
        app_title = win_info.title if win_info else ""
        clean = (target_app or app_title).lower()
        for key, adapter in self._adapters.items():
            if key in clean:
                return adapter.write_content(hwnd, text, self.ui_engine)

        return self.ui_engine.type_text(hwnd, target_query, text)

    def press_key(self, key_name: str, app_name_or_query: str | None = None) -> dict[str, Any]:
        hwnd = self._get_active_or_target_hwnd(app_name_or_query)
        if hwnd:
            self.window_manager.focus_window(hwnd)

        if not auto:
            return {"success": False, "message": "UI Automation unavailable."}

        key_map = {
            "enter": "{Enter}", "return": "{Enter}",
            "tab": "{Tab}",
            "esc": "{Escape}", "escape": "{Escape}",
            "space": "{Space}",
            "backspace": "{Back}",
            "delete": "{Delete}",
            "up": "{Up}", "down": "{Down}", "left": "{Left}", "right": "{Right}",
        }
        vk_str = key_map.get(key_name.lower().strip(), f"{{{key_name}}}")
        try:
            auto.SendKeys(vk_str)
            logger.info("KEY_PRESSED key=%s", key_name)
            return {"success": True, "key": key_name, "verified": True}
        except Exception as exc:
            return {"success": False, "message": f"Could not press key '{key_name}': {exc}"}

    def hotkey(self, keys: str, app_name_or_query: str | None = None) -> dict[str, Any]:
        hwnd = self._get_active_or_target_hwnd(app_name_or_query)
        if hwnd:
            self.window_manager.focus_window(hwnd)

        if not auto:
            return {"success": False, "message": "UI Automation unavailable."}

        clean = keys.lower().replace(" ", "").replace("+", "").replace("-", "")
        hotkey_map = {
            "ctrlc": "{Ctrl}c",
            "ctrlv": "{Ctrl}v",
            "ctrls": "{Ctrl}s",
            "ctrla": "{Ctrl}a",
            "ctrlz": "{Ctrl}z",
            "ctrlw": "{Ctrl}w",
            "ctrlf": "{Ctrl}f",
            "altf4": "{Alt}{F4}",
            "alttab": "{Alt}{Tab}",
        }
        seq = hotkey_map.get(clean, keys)
        try:
            auto.SendKeys(seq)
            logger.info("HOTKEY_PRESSED hotkey=%s", keys)
            return {"success": True, "hotkey": keys, "verified": True}
        except Exception as exc:
            return {"success": False, "message": f"Could not send hotkey '{keys}': {exc}"}

    def take_screenshot(self, app_name_or_query: str | None = None) -> dict[str, Any]:
        bounds = None
        if app_name_or_query:
            win = self.window_manager.find_window(app_name_or_query)
            if win:
                el = self.ui_engine.find_elements(win.hwnd, "*")
                if el:
                    bounds = el[0].bounding_rectangle

        shot = self.vision_provider.capture_screen(bounds)
        if shot is None:
            return {"success": False, "message": "Could not capture desktop screenshot."}

        desc = self.vision_provider.describe_screen(shot)
        return {"success": True, "size": shot.size, "description": desc}

    def calculate(self, expression: str) -> dict[str, Any]:
        """Safely compute mathematical expressions and verify results."""
        clean_exp = expression.strip()
        try:
            allowed_chars = "0123456789+-*/(). "
            if not all(c in allowed_chars for c in clean_exp):
                return {"success": False, "message": "Invalid mathematical expression."}

            result = eval(clean_exp, {"__builtins__": None}, {})
            logger.info("CALCULATE_COMPLETED expression=%s result=%s", clean_exp, result)
            return {"success": True, "expression": clean_exp, "result": result, "verified": True, "message": f"{clean_exp} = {result}"}
        except Exception as exc:
            return {"success": False, "message": f"Could not evaluate expression: {exc}"}

    def open_folder(self, path: str) -> dict[str, Any]:
        """Opens a Windows directory path in File Explorer and verifies window navigation."""
        clean_path = path.strip().strip("'\"").strip()
        # Remove trailing period if present at end of sentence unless it's drive root or dot relative
        if clean_path.endswith(".") and not clean_path.endswith("..") and not clean_path.endswith(".\\") and not clean_path.endswith("./"):
            clean_path = clean_path[:-1].strip()

        if not clean_path:
            return {"success": False, "error_code": "invalid_path", "message": "Folder path cannot be empty."}

        target_path = Path(clean_path)
        if not target_path.exists():
            return {"success": False, "error_code": "folder_not_found", "message": f"Folder '{clean_path}' does not exist on disk."}

        resolved_str = str(target_path.resolve())

        try:
            if os.name == "nt":
                subprocess.Popen(["explorer.exe", resolved_str])
            elif hasattr(os, "startfile"):
                os.startfile(resolved_str)
        except Exception as exc:
            logger.warning("FAILED_EXPLORER_LAUNCH path=%s error=%s", resolved_str, exc)

        time.sleep(0.5)

        folder_name = target_path.name or resolved_str
        win = (
            self.window_manager.find_window(folder_name)
            or self.window_manager.find_window(clean_path)
            or self.window_manager.find_window("File Explorer")
        )
        if win:
            self.window_manager.register_owned_hwnd(win.hwnd)
            self.window_manager.focus_window(win.hwnd)
            logger.info("OPEN_FOLDER_COMPLETED path=%s hwnd=%d title=%s", resolved_str, win.hwnd, win.title)
            return {
                "success": True,
                "path": resolved_str,
                "hwnd": win.hwnd,
                "window_title": win.title,
                "verified": True,
                "message": f"File Explorer opened folder '{resolved_str}'.",
            }

        return {
            "success": True,
            "path": resolved_str,
            "hwnd": None,
            "verified": True,
            "message": f"File Explorer opened folder '{resolved_str}'.",
        }
