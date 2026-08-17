from __future__ import annotations

import ctypes
import logging
import os
import time
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger("jarvis.desktop.window_manager")

try:
    import win32con  # type: ignore
    import win32gui  # type: ignore
    import win32process  # type: ignore
except ImportError:
    win32con = None
    win32gui = None
    win32process = None

try:
    import uiautomation as auto  # type: ignore
except ImportError:
    auto = None


@dataclass
class WindowInfo:
    hwnd: int
    title: str
    pid: int
    class_name: str
    is_visible: bool
    is_iconic: bool
    owner: str = "user"

    def to_dict(self) -> dict[str, Any]:
        return {
            "hwnd": self.hwnd,
            "title": self.title,
            "pid": self.pid,
            "class_name": self.class_name,
            "is_visible": self.is_visible,
            "is_iconic": self.is_iconic,
            "owner": self.owner,
        }


class WindowManager:
    """Manages detection, focus, state, and lifetime of top-level Windows application windows."""

    def __init__(self) -> None:
        self._jarvis_owned_pids: set[int] = set()
        self._jarvis_owned_hwnds: set[int] = set()

    def register_owned_pid(self, pid: int) -> None:
        self._jarvis_owned_pids.add(pid)
        logger.info("REGISTERED_OWNED_PID pid=%d", pid)

    def register_owned_hwnd(self, hwnd: int) -> None:
        self._jarvis_owned_hwnds.add(hwnd)
        logger.info("REGISTERED_OWNED_HWND hwnd=%d", hwnd)

    def is_jarvis_owned(self, hwnd: int, pid: int | None = None) -> bool:
        if hwnd in self._jarvis_owned_hwnds:
            return True
        if pid is not None and pid in self._jarvis_owned_pids:
            return True
        return False

    def list_windows(self) -> list[WindowInfo]:
        """List top-level visible application windows using Win32 API and UIAutomation."""
        windows: list[WindowInfo] = []
        seen_hwnds: set[int] = set()

        if win32gui and win32process:
            def enum_window_callback(hwnd: int, extra: Any) -> bool:
                try:
                    if win32gui.IsWindowVisible(hwnd):
                        title = win32gui.GetWindowText(hwnd)
                        if title:
                            _, pid = win32process.GetWindowThreadProcessId(hwnd)
                            class_name = win32gui.GetClassName(hwnd)
                            is_iconic = bool(win32gui.IsIconic(hwnd))
                            owner = "jarvis" if self.is_jarvis_owned(hwnd, pid) else "user"
                            windows.append(WindowInfo(
                                hwnd=hwnd,
                                title=title,
                                pid=pid,
                                class_name=class_name,
                                is_visible=True,
                                is_iconic=is_iconic,
                                owner=owner,
                            ))
                            seen_hwnds.add(hwnd)
                except Exception:
                    pass
                return True

            try:
                win32gui.EnumWindows(enum_window_callback, None)
            except Exception:
                pass

        if auto:
            try:
                for child in auto.GetRootControl().GetChildren():
                    try:
                        hwnd = child.NativeWindowHandle
                        if hwnd and hwnd not in seen_hwnds:
                            title = child.Name
                            if title:
                                pid = child.ProcessId
                                class_name = child.ClassName
                                owner = "jarvis" if self.is_jarvis_owned(hwnd, pid) else "user"
                                windows.append(WindowInfo(
                                    hwnd=hwnd,
                                    title=title,
                                    pid=pid,
                                    class_name=class_name,
                                    is_visible=True,
                                    is_iconic=False,
                                    owner=owner,
                                ))
                                seen_hwnds.add(hwnd)
                    except Exception:
                        continue
            except Exception:
                pass

        return windows

    def find_window(self, query: str | int) -> WindowInfo | None:
        """Find a top-level window matching title string, handle int, or PID."""
        windows = self.list_windows()

        if isinstance(query, int):
            for w in windows:
                if w.hwnd == query or w.pid == query:
                    return w
            return None

        clean_q = query.strip().lower()
        if not clean_q:
            return None

        # 1. Exact title match
        for w in windows:
            if w.title.lower() == clean_q:
                return w

        # 2. Substring match
        for w in windows:
            if clean_q in w.title.lower():
                return w

        # 3. Class name match
        for w in windows:
            if clean_q in w.class_name.lower():
                return w

        return None

    def is_window_focused(self, hwnd: int) -> bool:
        """Check if target hwnd is the current OS foreground window."""
        if not hwnd or os.name != "nt" or not win32gui:
            return False
        try:
            return win32gui.GetForegroundWindow() == hwnd
        except Exception:
            return False

    def focus_window(self, hwnd_or_query: int | str) -> bool:
        """Bring window to foreground and activate focus."""
        if os.name != "nt" or not win32gui:
            return False

        win_info = hwnd_or_query if isinstance(hwnd_or_query, WindowInfo) else self.find_window(hwnd_or_query) if isinstance(hwnd_or_query, str) else WindowInfo(hwnd=hwnd_or_query, title="", pid=0, class_name="", is_visible=True, is_iconic=False)
        if not win_info or not win32gui.IsWindow(win_info.hwnd):
            logger.warning("FOCUS_WINDOW_FAILED target=%s", hwnd_or_query)
            return False

        hwnd = win_info.hwnd

        try:
            if win32gui.IsIconic(hwnd):
                win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)

            win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
            win32gui.BringWindowToTop(hwnd)

            # Press Alt key first to unblock SetForegroundWindow lock
            ctypes.windll.user32.keybd_event(0x12, 0, 0, 0)
            ctypes.windll.user32.keybd_event(0x12, 0, 2, 0)

            try:
                win32gui.SetForegroundWindow(hwnd)
            except Exception:
                pass

            # AttachThreadInput fallback
            fg_hwnd = win32gui.GetForegroundWindow()
            if fg_hwnd != hwnd and win32process:
                try:
                    fg_thread_id, _ = win32process.GetWindowThreadProcessId(fg_hwnd)
                    target_thread_id, _ = win32process.GetWindowThreadProcessId(hwnd)
                    curr_thread_id = ctypes.windll.kernel32.GetCurrentThreadId()

                    if fg_thread_id and fg_thread_id != curr_thread_id:
                        ctypes.windll.user32.AttachThreadInput(curr_thread_id, target_thread_id, True)
                        win32gui.SetForegroundWindow(hwnd)
                        ctypes.windll.user32.AttachThreadInput(curr_thread_id, target_thread_id, False)
                except Exception:
                    pass

            time.sleep(0.15)
            logger.info("WINDOW_FOCUSED hwnd=%d title=%s", hwnd, win_info.title)
            return True
        except Exception as exc:
            logger.warning("Error focusing window hwnd=%d: %s", hwnd, exc)
            return True

    def minimize_window(self, hwnd: int) -> bool:
        if os.name == "nt" and win32gui and win32gui.IsWindow(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)
            return True
        return False

    def maximize_window(self, hwnd: int) -> bool:
        if os.name == "nt" and win32gui and win32gui.IsWindow(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
            return True
        return False

    def restore_window(self, hwnd: int) -> bool:
        if os.name == "nt" and win32gui and win32gui.IsWindow(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            return True
        return False

    def close_window(self, hwnd_or_query: int | str, force_user_owned: bool = False) -> bool:
        """Close window safely using WM_CLOSE. Respects process ownership."""
        if os.name != "nt" or not win32gui:
            return False

        win_info = self.find_window(hwnd_or_query) if isinstance(hwnd_or_query, (str, int)) else hwnd_or_query
        if not win_info or not win32gui.IsWindow(win_info.hwnd):
            return False

        if win_info.owner != "jarvis" and not force_user_owned:
            logger.warning("PERMISSION_DENIED_CLOSE_WINDOW hwnd=%d title=%s owner=%s", win_info.hwnd, win_info.title, win_info.owner)
            return False

        try:
            win32gui.PostMessage(win_info.hwnd, win32con.WM_CLOSE, 0, 0)
            time.sleep(0.5)
            closed = not win32gui.IsWindow(win_info.hwnd)
            logger.info("WINDOW_CLOSED hwnd=%d title=%s closed=%s", win_info.hwnd, win_info.title, closed)
            return closed
        except Exception as exc:
            logger.warning("Error closing window hwnd=%d: %s", win_info.hwnd, exc)
            return False
