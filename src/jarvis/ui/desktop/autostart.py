from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger("jarvis.desktop.autostart")

try:
    import winreg  # type: ignore
except ImportError:
    winreg = None

REG_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
REG_APP_NAME = "JarvisAI"


def resolve_autostart_command(working_dir: str | Path | None = None, start_minimized: bool = False) -> str:
    """Resolve production or development command line for Windows startup."""
    # Production compiled binary check (PyInstaller / Nuitka / cx_Freeze / Jarvis.exe)
    is_frozen = getattr(sys, "frozen", False) or sys.executable.lower().endswith("jarvis.exe")
    suffix = " --minimized" if start_minimized else ""
    if is_frozen:
        exe_path = Path(sys.executable).resolve()
        return f'"{exe_path}"{suffix}'

    # Development mode: Use pythonw.exe to prevent black console / terminal window on boot
    py_exe = Path(sys.executable).resolve()
    pyw_exe = py_exe.parent / "pythonw.exe"
    if not pyw_exe.is_file():
        pyw_exe = py_exe

    return f'"{pyw_exe}" -m jarvis.ui.gui{suffix}'


class AutostartManager:
    """Manages Windows Registry autostart configuration for Jarvis."""

    @staticmethod
    def is_autostart_enabled(reg_key_path: str = REG_KEY_PATH, app_name: str = REG_APP_NAME) -> bool:
        """Check if Jarvis autostart registry entry exists."""
        if os.name != "nt" or not winreg:
            return False
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_key_path, 0, winreg.KEY_READ)
            try:
                winreg.QueryValueEx(key, app_name)
                winreg.CloseKey(key)
                return True
            except FileNotFoundError:
                winreg.CloseKey(key)
                return False
        except Exception as exc:
            logger.warning("AUTOSTART_CHECK_FAILED: %s", exc)
            return False

    @staticmethod
    def set_autostart(enable: bool, reg_key_path: str = REG_KEY_PATH, app_name: str = REG_APP_NAME, working_dir: str | Path | None = None, start_minimized: bool = False) -> bool:
        """Enable or disable Jarvis Windows autostart registry entry."""
        if os.name != "nt" or not winreg:
            logger.info("AUTOSTART_SKIPPED non_windows_os")
            return False

        try:
            try:
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_key_path, 0, winreg.KEY_ALL_ACCESS)
            except FileNotFoundError:
                if enable:
                    key = winreg.CreateKey(winreg.HKEY_CURRENT_USER, reg_key_path)
                else:
                    return True

            if enable:
                cmd_str = resolve_autostart_command(working_dir, start_minimized=start_minimized)
                winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, cmd_str)
                logger.info("AUTOSTART_ENABLED cmd=%s", cmd_str)
            else:
                try:
                    winreg.DeleteValue(key, app_name)
                    logger.info("AUTOSTART_DISABLED")
                except FileNotFoundError:
                    pass
            winreg.CloseKey(key)
            return True
        except Exception as exc:
            logger.error("AUTOSTART_UPDATE_FAILED enable=%s error=%s", enable, exc)
            return False
