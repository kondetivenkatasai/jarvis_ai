from __future__ import annotations

import ast
import csv
import ctypes
import operator
import os
import platform
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, Field

from jarvis.domain.models import PermissionLevel, ToolResult
from jarvis.security.permissions import classify_terminal_command
from jarvis.tools.base import Tool


class CalculatorInput(BaseModel):
    expression: str = Field(min_length=1, max_length=500)


class CalculatorTool(Tool[CalculatorInput]):
    name = "calculator"
    description = "Evaluate a basic arithmetic expression."
    input_model = CalculatorInput
    permission_level = PermissionLevel.SAFE
    _operators: dict[type[Any], Any] = {
        ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
        ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos,
    }

    def execute(self, arguments: CalculatorInput) -> ToolResult:
        try:
            value = self._evaluate(ast.parse(arguments.expression, mode="eval").body)
            return ToolResult(success=True, content=str(value), data={"value": value})
        except (SyntaxError, TypeError, ValueError, ZeroDivisionError) as exc:
            return ToolResult(success=False, content="Could not evaluate expression.", error_code="invalid_expression", data={"detail": str(exc)})

    def _evaluate(self, node: ast.expr) -> int | float:
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in self._operators:
            return self._operators[type(node.op)](self._evaluate(node.left), self._evaluate(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in self._operators:
            return self._operators[type(node.op)](self._evaluate(node.operand))
        raise ValueError("Only numeric arithmetic is allowed")


class PathInput(BaseModel):
    path: str | None = None
    name: str | None = None
    location: str | None = None

    def target_path_str(self) -> str:
        if self.path:
            return self.path
        if self.name:
            return self.name
        raise ValueError("PathInput requires either 'path' or 'name'.")


class WriteInput(PathInput):
    content: str
    overwrite: bool = False


class TerminalInput(BaseModel):
    command: str = Field(min_length=1, max_length=1000)
    timeout_seconds: int = Field(default=30, ge=1, le=120)


class WebSearchInput(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    count: int = Field(default=5, ge=1, le=10)


class WorkspaceTool(Tool[PathInput]):
    def __init__(self, workspace_root: Path) -> None:
        self.workspace_root = workspace_root.resolve()
        self.desktop_root = _windows_user_directory("desktop")

    def resolve_user_directory(self, location: str) -> Path:
        loc = location.lower().strip()
        if loc in {"workspace", "jarvis_workspace", "jarvis workspace"}:
            return self.workspace_root
        return _windows_user_directory(loc)

    def resolve_path(self, arguments: PathInput | str, location: str | None = None) -> Path:
        if isinstance(arguments, str):
            raw_path = arguments
            loc = location
        else:
            raw_path = arguments.target_path_str()
            loc = arguments.location or location

        normalized = raw_path.replace("\\", "/")
        path_obj = Path(raw_path)

        if path_obj.is_absolute() or (loc and loc.lower() == "explicit"):
            candidate = path_obj.resolve()
            self._validate_security_boundary(candidate)
            return candidate

        lowered_normalized = normalized.lower()
        prefixes = {
            "desktop/": "desktop",
            "documents/": "documents",
            "downloads/": "downloads",
            "pictures/": "pictures",
            "videos/": "videos",
            "music/": "music",
            "workspace/": "workspace",
            "jarvis workspace/": "workspace",
            "jarvis_workspace/": "workspace",
        }
        for prefix_str, loc_key in prefixes.items():
            if lowered_normalized.startswith(prefix_str):
                loc = loc_key
                raw_path = normalized[len(prefix_str):]
                break

        effective_loc = (loc or "workspace").lower()
        if effective_loc in {"workspace", "jarvis_workspace", "jarvis workspace"}:
            base_dir = self.workspace_root
        else:
            base_dir = self.resolve_user_directory(effective_loc)

        candidate = (base_dir / raw_path).resolve()
        self._validate_security_boundary(candidate, allowed_root=base_dir)
        return candidate

    def _validate_security_boundary(self, candidate: Path, allowed_root: Path | None = None) -> None:
        lowered_str = str(candidate).lower()
        forbidden_system_dirs = ("c:\\windows", "c:\\program files", "c:\\program files (x86)", "c:\\system32")
        if any(lowered_str.startswith(sys_dir) for sys_dir in forbidden_system_dirs):
            raise ValueError(f"Path '{candidate}' accesses a restricted system directory.")
        if allowed_root:
            allowed_root = allowed_root.resolve()
            permitted = (candidate == allowed_root or allowed_root in candidate.parents)
            if not permitted:
                raise ValueError(f"Path '{candidate}' escapes the allowed location '{allowed_root}'.")


class ReadFileTool(WorkspaceTool):
    name = "read_file"
    description = "Read a UTF-8 text file inside a user location or workspace."
    input_model = PathInput
    permission_level = PermissionLevel.READ_ONLY
    aliases = ["filesystem_read"]

    def execute(self, arguments: PathInput) -> ToolResult:
        try:
            path = self.resolve_path(arguments)
            raw_target = arguments.target_path_str()
            if not path.is_file() and len(Path(raw_target).parts) == 1:
                search_roots = [
                    self.workspace_root,
                    self.resolve_user_directory("desktop"),
                    self.resolve_user_directory("documents"),
                    self.resolve_user_directory("downloads"),
                ]
                matches = []
                for root_dir in search_roots:
                    if root_dir.is_dir():
                        matches.extend([item for item in root_dir.rglob(raw_target) if item.is_file()])
                if len(matches) == 1:
                    path = matches[0]
            if not path.is_file():
                return ToolResult(success=False, content="File does not exist.", error_code="not_found")
            return ToolResult(success=True, content=path.read_text(encoding="utf-8"), data={"path": str(path)})
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            return ToolResult(success=False, content="Could not read file.", error_code="read_error", data={"detail": str(exc)})


class WriteFileTool(WorkspaceTool):
    name = "write_file"
    description = "Create or write a UTF-8 text file; overwrites need explicit confirmation."
    input_model = WriteInput
    permission_level = PermissionLevel.CONFIRMATION_REQUIRED
    aliases = ["filesystem_write"]

    def permission_for(self, arguments: WriteInput) -> PermissionLevel:
        return PermissionLevel.CONFIRMATION_REQUIRED if arguments.overwrite else PermissionLevel.SAFE

    def execute(self, arguments: WriteInput) -> ToolResult:
        try:
            path = self.resolve_path(arguments)
            if path.exists() and path.stat().st_size > 0 and not arguments.overwrite:
                return ToolResult(success=False, content="File already exists; use overwrite after confirmation.", error_code="already_exists")
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(arguments.content, encoding="utf-8")
            verified = path.is_file() and path.read_text(encoding="utf-8") == arguments.content
            return ToolResult(
                success=verified,
                content=f"Created and verified {path.name} at {path}." if verified else "File verification failed.",
                data={"path": str(path), "verified": verified, "content_matches": verified},
                error_code=None if verified else "verification_failed",
            )
        except (OSError, ValueError) as exc:
            return ToolResult(success=False, content="Could not write file.", error_code="write_error", data={"detail": str(exc)})


class CreateFileTool(WriteFileTool):
    name = "create_file"
    description = "Create a new file in a user location or workspace."


class CreateFolderTool(WorkspaceTool):
    name = "create_folder"
    description = "Create a folder inside a user location or workspace and verify it exists."
    input_model = PathInput
    permission_level = PermissionLevel.SAFE

    def execute(self, arguments: PathInput) -> ToolResult:
        try:
            path = self.resolve_path(arguments)
            path.mkdir(parents=True, exist_ok=True)
            verified = path.is_dir()
            return ToolResult(
                success=verified,
                content=f"Created folder {path.name} at {path}." if verified else "Folder verification failed.",
                data={"path": str(path), "verified": verified},
                error_code=None if verified else "verification_failed",
            )
        except (OSError, ValueError) as exc:
            return ToolResult(success=False, content="Could not create folder.", error_code="create_error", data={"detail": str(exc)})


class SearchFilesInput(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    path: str = "."
    location: str | None = None


class SearchFilesTool(WorkspaceTool):
    name = "search_files"
    description = "Search file names for a text fragment."
    input_model = SearchFilesInput
    permission_level = PermissionLevel.READ_ONLY

    def execute(self, arguments: SearchFilesInput) -> ToolResult:
        try:
            root = self.resolve_path(arguments.path)
            if not root.is_dir():
                return ToolResult(success=False, content="Search directory does not exist.", error_code="not_found")
            matches = [str(item.relative_to(self.workspace_root)) for item in root.rglob("*") if arguments.query.lower() in item.name.lower()][:200]
            return ToolResult(success=True, content="\n".join(matches) or "No matching files.", data={"matches": matches})
        except (OSError, ValueError) as exc:
            return ToolResult(success=False, content="Could not search files.", error_code="search_error", data={"detail": str(exc)})


class ApplicationInput(BaseModel):
    application: str = Field(min_length=1, max_length=100)


class EmptyInput(BaseModel):
    pass


class OpenApplicationTool(Tool[ApplicationInput]):
    name = "open_application"
    description = "Open an installed Windows application by an approved common name and verify its process."
    input_model = ApplicationInput
    permission_level = PermissionLevel.SAFE
    _aliases = {"chrome": "chrome.exe", "google chrome": "chrome.exe", "notepad": "notepad.exe", "calculator": "calc.exe", "explorer": "explorer.exe", "edge": "msedge.exe"}

    def execute(self, arguments: ApplicationInput) -> ToolResult:
        executable = self._aliases.get(arguments.application.strip().lower())
        if not executable:
            return ToolResult(success=False, content="Application is not in the approved launcher list.", error_code="unsupported_application")
        try:
            launch_target = _find_application(executable) or executable
            subprocess.Popen([str(launch_target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            verified = _process_is_running(executable)
            return ToolResult(success=verified, content=f"Opened {arguments.application}." if verified else "Application launch could not be verified.", data={"application": arguments.application, "verified": verified}, error_code=None if verified else "verification_failed")
        except (OSError, subprocess.SubprocessError) as exc:
            return ToolResult(success=False, content="Could not open application.", error_code="launch_error", data={"detail": str(exc)})


class CloseApplicationTool(OpenApplicationTool):
    name = "close_application"
    description = "Close an approved application; requires confirmation."
    permission_level = PermissionLevel.CONFIRMATION_REQUIRED

    def execute(self, arguments: ApplicationInput) -> ToolResult:
        executable = self._aliases.get(arguments.application.strip().lower())
        if not executable:
            return ToolResult(success=False, content="Application is not in the approved launcher list.", error_code="unsupported_application")
        completed = subprocess.run(["taskkill", "/IM", executable], capture_output=True, text=True, timeout=10, check=False)
        return ToolResult(success=completed.returncode == 0, content=f"Closed {arguments.application}." if completed.returncode == 0 else completed.stderr or "Application was not running.", error_code=None if completed.returncode == 0 else "not_running")


class ListRunningApplicationsTool(Tool[EmptyInput]):
    name = "list_running_applications"
    description = "List currently running Windows applications."
    input_model = EmptyInput
    permission_level = PermissionLevel.READ_ONLY
    aliases = ["list_running_apps"]

    def execute(self, arguments: EmptyInput) -> ToolResult:
        try:
            completed = subprocess.run(["tasklist", "/FO", "CSV", "/NH"], capture_output=True, text=True, timeout=15, check=False)
            applications = [
                {"name": row[0], "pid": int(row[1]), "memory": row[4]}
                for row in csv.reader(completed.stdout.splitlines())
                if len(row) >= 5 and row[1].isdigit()
            ]
            return ToolResult(
                success=completed.returncode == 0,
                content=f"Found {len(applications)} running applications.",
                data={"applications": applications, "verified": completed.returncode == 0},
                error_code=None if completed.returncode == 0 else "process_list_error",
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return ToolResult(success=False, content="Could not list applications.", error_code="process_list_error", data={"detail": str(exc)})


class GetSystemInformationTool(Tool[EmptyInput]):
    name = "get_system_information"
    description = "Read basic operating system and machine information."
    input_model = EmptyInput
    permission_level = PermissionLevel.READ_ONLY

    def execute(self, arguments: EmptyInput) -> ToolResult:
        data = {"system": platform.system(), "release": platform.release(), "version": platform.version(), "machine": platform.machine(), "python": platform.python_version(), "cpu_count": os.cpu_count()}
        return ToolResult(success=True, content=f"{data['system']} {data['release']} on {data['machine']}", data=data)


class ListDirectoryTool(WorkspaceTool):
    name = "directory_list"
    description = "List entries in a workspace directory."
    input_model = PathInput
    permission_level = PermissionLevel.SAFE

    def execute(self, arguments: PathInput) -> ToolResult:
        try:
            path = self.resolve_path(arguments.path)
            if not path.is_dir():
                return ToolResult(success=False, content="Directory does not exist.", error_code="not_found")
            entries = [{"name": item.name, "kind": "directory" if item.is_dir() else "file"} for item in sorted(path.iterdir())]
            return ToolResult(success=True, content="\n".join(item["name"] for item in entries) or "(empty)", data={"entries": entries})
        except (OSError, ValueError) as exc:
            return ToolResult(success=False, content="Could not list directory.", error_code="list_error", data={"detail": str(exc)})


class TerminalTool(Tool[TerminalInput]):
    name = "terminal_execute"
    description = "Run one terminal command with bounded output and timeout."
    input_model = TerminalInput
    permission_level = PermissionLevel.CONFIRMATION_REQUIRED

    def __init__(self, workspace_root: Path) -> None:
        self.workspace_root = workspace_root.resolve()

    def permission_for(self, arguments: TerminalInput) -> PermissionLevel:
        return classify_terminal_command(arguments.command)

    def execute(self, arguments: TerminalInput) -> ToolResult:
        try:
            completed = subprocess.run(arguments.command, cwd=self.workspace_root, shell=True, text=True, capture_output=True, timeout=arguments.timeout_seconds, check=False)
            output = (completed.stdout + completed.stderr)[-10_000:]
            return ToolResult(success=completed.returncode == 0, content=output or "(no output)", data={"return_code": completed.returncode}, error_code=None if completed.returncode == 0 else "non_zero_exit")
        except subprocess.TimeoutExpired:
            return ToolResult(success=False, content="Command timed out.", error_code="timeout")
        except OSError as exc:
            return ToolResult(success=False, content="Could not execute command.", error_code="execution_error", data={"detail": str(exc)})


class ExecuteSafeCommandTool(TerminalTool):
    """Named public command tool; policy determines whether confirmation is needed."""

    name = "execute_safe_command"
    description = "Execute a bounded Windows command only after central policy validation."


def _find_application(executable: str) -> Path | None:
    """Locate common Windows installations without accepting an arbitrary executable path."""
    if executable not in {"chrome.exe", "msedge.exe"}:
        return None
    program_files = [os.environ.get("PROGRAMFILES"), os.environ.get("PROGRAMFILES(X86)"), os.environ.get("LOCALAPPDATA")]
    relative = {
        "chrome.exe": ["Google/Chrome/Application/chrome.exe"],
        "msedge.exe": ["Microsoft/Edge/Application/msedge.exe"],
    }[executable]
    for base in filter(None, program_files):
        for suffix in relative:
            path = Path(base) / suffix
            if path.is_file():
                return path
    return None


def _process_is_running(executable: str, attempts: int = 10) -> bool:
    for _ in range(attempts):
        check = subprocess.run(
            ["tasklist", "/FI", f"IMAGENAME eq {executable}"],
            capture_output=True, text=True, timeout=10, check=False,
        )
        if executable.lower() in check.stdout.lower():
            return True
        time.sleep(0.2)
    return False


def _windows_user_directory(kind: str) -> Path:
    """Dynamically resolve Windows user directories via Win32 Shell APIs."""
    kind_lower = kind.lower().strip()
    if os.name != "nt":
        folder_names = {
            "desktop": "Desktop", "documents": "Documents", "downloads": "Downloads",
            "pictures": "Pictures", "videos": "Videos", "music": "Music",
        }
        return (Path.home() / folder_names.get(kind_lower, kind_lower.capitalize())).resolve()

    csidl_map = {
        "desktop": 0x0010,    # CSIDL_DESKTOPDIRECTORY
        "documents": 0x0005,  # CSIDL_PERSONAL / CSIDL_MYDOCUMENTS
        "pictures": 0x0027,   # CSIDL_MYPICTURES
        "videos": 0x000E,     # CSIDL_MYVIDEO
        "music": 0x000D,      # CSIDL_MYMUSIC
    }

    if kind_lower in csidl_map:
        buffer = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, csidl_map[kind_lower], None, 0, buffer) == 0:
            return Path(buffer.value).resolve()

    if kind_lower == "downloads":
        try:
            class GUID(ctypes.Structure):
                _fields_ = [
                    ("Data1", ctypes.c_ulong),
                    ("Data2", ctypes.c_ushort),
                    ("Data3", ctypes.c_ushort),
                    ("Data4", ctypes.c_byte * 8),
                ]
            folder_id = GUID(0x374DE290, 0x123F, 0x4565, (ctypes.c_byte * 8)(0x91, 0x64, 0x39, 0xC4, 0x92, 0x5E, 0x46, 0x7B))
            p_path = ctypes.c_wchar_p()
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(folder_id), 0, None, ctypes.byref(p_path)) == 0 and p_path.value:
                path_val = p_path.value
                ctypes.windll.ole32.CoTaskMemFree(p_path)
                return Path(path_val).resolve()
        except Exception:
            pass

    fallback_names = {
        "desktop": "Desktop", "documents": "Documents", "downloads": "Downloads",
        "pictures": "Pictures", "videos": "Videos", "music": "Music",
    }
    folder = fallback_names.get(kind_lower, kind_lower.capitalize())
    return (Path.home() / folder).resolve()


class WebSearchTool(Tool[WebSearchInput]):
    name = "web_search"
    description = "Search the web via a configured JSON search endpoint."
    input_model = WebSearchInput
    permission_level = PermissionLevel.SAFE

    def __init__(self, endpoint: str | None, api_key: str | None) -> None:
        self.endpoint, self.api_key = endpoint, api_key

    def execute(self, arguments: WebSearchInput) -> ToolResult:
        if not self.endpoint:
            return ToolResult(success=False, content="Web search is not configured.", error_code="not_configured")
        try:
            headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
            response = httpx.get(self.endpoint, params={"q": arguments.query, "count": arguments.count}, headers=headers, timeout=15)
            response.raise_for_status()
            payload = response.json()
            return ToolResult(success=True, content="Web search completed.", data={"results": payload})
        except (httpx.HTTPError, ValueError) as exc:
            return ToolResult(success=False, content="Web search failed.", error_code="search_error", data={"detail": str(exc)})


class RecallMemoryInput(BaseModel):
    query: str = Field(min_length=1, max_length=500)


class RecallMemoryTool(Tool[RecallMemoryInput]):
    name = "recall_memory"
    description = "Recall or search stored user memories and preferences."
    input_model = RecallMemoryInput
    permission_level = PermissionLevel.READ_ONLY
    aliases = ["search_memories"]

    def __init__(self, vector_store: Any = None) -> None:
        self.vector_store = vector_store

    def execute(self, arguments: RecallMemoryInput) -> ToolResult:
        if not self.vector_store:
            return ToolResult(success=False, content="Memory store not available.", error_code="no_memory")
        matches = self.vector_store.search(arguments.query, limit=5)
        if not matches:
            sim_results = self.vector_store.similarity_search(arguments.query, top_k=5)
            matches = [(k, v) for k, v, _ in sim_results]
        if not matches:
            return ToolResult(success=True, content="No relevant memories found.", data={"memories": {}})
        formatted = "\n".join(f"{k}: {v}" for k, v in matches)
        return ToolResult(success=True, content=formatted, data={"memories": dict(matches)})
