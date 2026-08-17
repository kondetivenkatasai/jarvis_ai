from __future__ import annotations

import logging
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger("jarvis.desktop.app_registry")

try:
    import winreg  # type: ignore
except ImportError:
    winreg = None


@dataclass
class AppCandidate:
    name: str
    display_name: str
    executable_path: Path
    source: str
    score: int = 0


class AppRegistry:
    """Discovers installed and running Windows applications dynamically."""

    STATIC_ALIASES: dict[str, list[str]] = {
        "notepad": ["notepad.exe"],
        "calculator": ["calc.exe", "calculatorapp.exe"],
        "calc": ["calc.exe"],
        "vs code": ["code.exe", "code"],
        "vscode": ["code.exe", "code"],
        "visual studio code": ["code.exe"],
        "file explorer": ["explorer.exe"],
        "explorer": ["explorer.exe"],
        "downloads": ["explorer.exe"],
        "chrome": ["chrome.exe"],
        "google chrome": ["chrome.exe"],
        "paint": ["mspaint.exe"],
        "mspaint": ["mspaint.exe"],
        "wordpad": ["wordpad.exe"],
        "edge": ["msedge.exe"],
        "microsoft edge": ["msedge.exe"],
        "cmd": ["cmd.exe"],
        "command prompt": ["cmd.exe"],
        "powershell": ["powershell.exe"],
        "youtube": ["youtube.exe"],
        "youtube desktop": ["youtube.exe"],
        "spotify": ["spotify.exe"],
        "spotify desktop": ["spotify.exe"],
        "github": ["githubdesktop.exe", "github.exe"],
        "github desktop": ["githubdesktop.exe"],
        "github desktop app": ["githubdesktop.exe"],
        "gmail": ["gmail.exe"],
        "gmail desktop": ["gmail.exe"],
    }

    def __init__(self) -> None:
        self._cache: dict[str, Path] = {}

    def resolve_application(self, name_or_query: str) -> Path | None:
        """Resolve a natural-language application name to an executable path."""
        clean = name_or_query.strip().lower()
        if not clean:
            return None

        # Check explicit path
        if os.name == "nt" and ("\\" in name_or_query or "/" in name_or_query or name_or_query.endswith(".exe")):
            p = Path(name_or_query)
            if p.is_file():
                return p.resolve()

        if clean in self._cache:
            return self._cache[clean]

        candidates = self.discover_candidates(clean)
        if not candidates:
            logger.warning("APP_NOT_FOUND query=%s", name_or_query)
            return None

        best = max(candidates, key=lambda c: c.score)
        logger.info("APP_RESOLVED query=%s resolved=%s score=%d source=%s", name_or_query, best.executable_path, best.score, best.source)
        self._cache[clean] = best.executable_path
        return best.executable_path

    def discover_candidates(self, query: str) -> list[AppCandidate]:
        clean = query.strip().lower()
        results: list[AppCandidate] = []

        # 1. Alias / Known list matching
        if clean in self.STATIC_ALIASES:
            for exe_name in self.STATIC_ALIASES[clean]:
                found = self._locate_executable(exe_name)
                if found:
                    results.append(AppCandidate(name=clean, display_name=clean.title(), executable_path=found, source="static_alias", score=100))
            if results:
                return results

        # 2. Check PATH via shutil.which
        which_path = shutil.which(clean if clean.endswith(".exe") else f"{clean}.exe")
        if which_path:
            p = Path(which_path).resolve()
            if p.is_file():
                results.append(AppCandidate(name=clean, display_name=p.stem, executable_path=p, source="path_env", score=90))
                return results

        # 3. Check App Paths in Windows Registry
        reg_paths = self._scan_app_paths_registry(clean)
        if reg_paths:
            return reg_paths

        # 4. Check Start Menu Shortcuts (.lnk)
        start_menu_paths = self._scan_start_menu_shortcuts(clean)
        if start_menu_paths:
            return start_menu_paths

        # 5. Check Common Program Files Directories
        prog_paths = self._scan_program_files(clean)
        return prog_paths

    def _locate_executable(self, exe_name: str) -> Path | None:
        """Locate common Windows executables across System32, Program Files, LocalAppData."""
        direct_which = shutil.which(exe_name)
        if direct_which and Path(direct_which).is_file():
            return Path(direct_which).resolve()

        sys_root = os.environ.get("SystemRoot", "C:\\Windows")
        sys32 = Path(sys_root) / "System32" / exe_name
        if sys32.is_file():
            return sys32.resolve()

        win_dir = Path(sys_root) / exe_name
        if win_dir.is_file():
            return win_dir.resolve()

        search_bases = [
            os.environ.get("PROGRAMFILES"),
            os.environ.get("PROGRAMFILES(X86)"),
            os.environ.get("LOCALAPPDATA"),
        ]
        sub_paths = {
            "chrome.exe": ["Google/Chrome/Application/chrome.exe"],
            "msedge.exe": ["Microsoft/Edge/Application/msedge.exe"],
            "code.exe": ["Programs/Microsoft VS Code/Code.exe", "Microsoft VS Code/Code.exe"],
        }
        rel_list = sub_paths.get(exe_name.lower(), [])
        for base in filter(None, search_bases):
            for rel in rel_list:
                cand = Path(base) / rel
                if cand.is_file():
                    return cand.resolve()

        return None

    def _scan_app_paths_registry(self, query: str) -> list[AppCandidate]:
        if not winreg or os.name != "nt":
            return []
        candidates: list[AppCandidate] = []
        reg_locations = [
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"),
        ]
        for hkey, subkey_path in reg_locations:
            try:
                with winreg.OpenKey(hkey, subkey_path) as key:
                    count = winreg.QueryInfoKey(key)[0]
                    for i in range(count):
                        try:
                            item_name = winreg.EnumKey(key, i)
                            item_stem = Path(item_name).stem.lower()
                            if item_stem == query or item_stem.startswith(f"{query} "):
                                with winreg.OpenKey(key, item_name) as item_key:
                                    val, _ = winreg.QueryValueEx(item_key, "")
                                    if val and Path(val).is_file():
                                        score = 95 if item_stem == query else 75
                                        candidates.append(AppCandidate(name=item_name, display_name=item_name, executable_path=Path(val).resolve(), source="registry_app_paths", score=score))
                        except Exception:
                            continue
            except Exception:
                continue
        return candidates

    def _scan_start_menu_shortcuts(self, query: str) -> list[AppCandidate]:
        if os.name != "nt":
            return []
        candidates: list[AppCandidate] = []
        start_dirs = [
            Path(os.environ.get("PROGRAMDATA", "C:\\ProgramData")) / r"Microsoft\Windows\Start Menu\Programs",
            Path(os.environ.get("APPDATA", "")) / r"Microsoft\Windows\Start Menu\Programs",
        ]
        for base_dir in start_dirs:
            if not base_dir.is_dir():
                continue
            for root, _, files in os.walk(base_dir):
                for f in files:
                    if f.lower().endswith(".lnk"):
                        stem = f[:-4].lower()
                        if stem == query or stem.startswith(f"{query} "):
                            shortcut_path = Path(root) / f
                            target_exe = self._resolve_lnk_target(shortcut_path)
                            if target_exe and target_exe.is_file():
                                score = 90 if stem == query else 70
                                exe_name = target_exe.name.lower()
                                final_path = shortcut_path if ("proxy" in exe_name or "chrome" in exe_name or "msedge" in exe_name) else target_exe
                                candidates.append(AppCandidate(name=f[:-4], display_name=f[:-4], executable_path=final_path, source="start_menu", score=score))
        return candidates

    def _resolve_lnk_target(self, lnk_path: Path) -> Path | None:
        """Extract target executable path from a Windows .lnk shortcut."""
        try:
            import win32com.client  # type: ignore
            shell = win32com.client.Dispatch("WScript.Shell")
            shortcut = shell.CreateShortCut(str(lnk_path))
            target = shortcut.TargetPath
            if target and Path(target).is_file():
                return Path(target).resolve()
        except Exception:
            pass
        return None

    def _scan_program_files(self, query: str) -> list[AppCandidate]:
        candidates: list[AppCandidate] = []
        bases = [
            os.environ.get("PROGRAMFILES"),
            os.environ.get("PROGRAMFILES(X86)"),
            os.environ.get("LOCALAPPDATA"),
        ]
        for base in filter(None, bases):
            base_p = Path(base)
            if not base_p.is_dir():
                continue
            for root, dirs, files in os.walk(base_p):
                # Don't descend more than 3 levels to keep scanning fast
                try:
                    depth = len(Path(root).relative_to(base_p).parts)
                    if depth >= 3:
                        dirs[:] = []
                except Exception:
                    dirs[:] = []
                    continue
                for f in files:
                    if f.lower().endswith(".exe"):
                        stem = f[:-4].lower()
                        if stem == query or stem.startswith(f"{query} "):
                            full = Path(root) / f
                            if full.is_file():
                                candidates.append(AppCandidate(name=f, display_name=f, executable_path=full, source="program_files_scan", score=60))
                                if len(candidates) >= 5:
                                    return candidates
        return candidates
