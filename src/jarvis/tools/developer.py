from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from jarvis.application.process_manager import ProcessManager
from jarvis.config import Settings
from jarvis.domain.models import PermissionLevel, ToolResult
from jarvis.tools.base import Tool
from jarvis.tools.terminal import ExecuteCommandInput, ExecuteCommandTool


class EmptyInput(BaseModel):
    pass


class WorkingDirInput(BaseModel):
    working_directory: str | None = Field(default=None, description="Project directory path")


class RunTestsInput(WorkingDirInput):
    extra_args: str | None = Field(default=None, description="Optional extra arguments for test runner")


class BuildProjectInput(WorkingDirInput):
    extra_args: str | None = Field(default=None, description="Optional extra arguments for build runner")


class StartDevServerInput(WorkingDirInput):
    port: int | None = Field(default=None, ge=1, le=65535)


class StopProcessInput(BaseModel):
    process_id: str = Field(min_length=1, max_length=100)


StopJarvisProcessInput = StopProcessInput



class InspectProjectTool(Tool[WorkingDirInput]):
    name = "inspect_project"
    description = "Inspect project files to detect stack, framework, package manager, and build scripts."
    input_model = WorkingDirInput
    permission_level = PermissionLevel.READ_ONLY

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def execute(self, arguments: WorkingDirInput) -> ToolResult:
        root = (Path(arguments.working_directory).resolve() if arguments.working_directory else self.settings.resolved_workspace_root)
        if not root.is_dir():
            return ToolResult(success=False, content=f"Directory '{root}' does not exist.", error_code="not_found")

        info: dict[str, Any] = {
            "root": str(root),
            "project_type": "unknown",
            "framework": None,
            "package_manager": "unknown",
            "test_framework": "unknown",
            "scripts": {},
        }

        # Check Node.js / JavaScript
        pkg_json_path = root / "package.json"
        if pkg_json_path.is_file():
            info["project_type"] = "node"
            info["package_manager"] = "npm"
            try:
                pkg_data = json.loads(pkg_json_path.read_text(encoding="utf-8"))
                info["scripts"] = pkg_data.get("scripts", {})
                deps = {**pkg_data.get("dependencies", {}), **pkg_data.get("devDependencies", {})}
                if "vite" in deps:
                    info["framework"] = "vite"
                elif "next" in deps:
                    info["framework"] = "next"
                elif "react" in deps:
                    info["framework"] = "react"
                elif "express" in deps:
                    info["framework"] = "express"
                elif "vue" in deps:
                    info["framework"] = "vue"

                if "jest" in deps:
                    info["test_framework"] = "jest"
                elif "vitest" in deps:
                    info["test_framework"] = "vitest"
                elif "mocha" in deps:
                    info["test_framework"] = "mocha"
                elif "scripts" in pkg_data and "test" in pkg_data["scripts"]:
                    info["test_framework"] = "npm test"
            except Exception:
                pass

        # Check Python
        pyproject_path = root / "pyproject.toml"
        req_path = root / "requirements.txt"
        setup_path = root / "setup.py"
        if pyproject_path.is_file() or req_path.is_file() or setup_path.is_file():
            if info["project_type"] == "unknown":
                info["project_type"] = "python"
                info["package_manager"] = "pip"
            info["test_framework"] = "pytest"
            try:
                content = ""
                if pyproject_path.is_file():
                    content += pyproject_path.read_text(encoding="utf-8")
                if req_path.is_file():
                    content += req_path.read_text(encoding="utf-8")
                if "fastapi" in content.lower():
                    info["framework"] = "fastapi"
                elif "django" in content.lower():
                    info["framework"] = "django"
                elif "flask" in content.lower():
                    info["framework"] = "flask"
            except Exception:
                pass

        # Check Java
        if (root / "pom.xml").is_file() or (root / "build.gradle").is_file():
            info["project_type"] = "java"
            info["package_manager"] = "maven" if (root / "pom.xml").is_file() else "gradle"

        # Check C++
        if (root / "CMakeLists.txt").is_file():
            info["project_type"] = "cpp"
            info["package_manager"] = "cmake"

        # Check .NET
        if list(root.glob("*.csproj")) or list(root.glob("*.sln")):
            info["project_type"] = "dotnet"
            info["package_manager"] = "nuget"

        summary = f"Project Type: {info['project_type']} | Framework: {info['framework'] or 'N/A'} | Package Manager: {info['package_manager']} | Root: {info['root']}"
        return ToolResult(success=True, content=summary, data=info)


class GetRuntimeVersionsTool(Tool[EmptyInput]):
    name = "get_runtime_versions"
    description = "Detect installed runtime versions (Python, Node, npm, Git, Java, Docker)."
    input_model = EmptyInput
    permission_level = PermissionLevel.READ_ONLY

    def execute(self, arguments: EmptyInput) -> ToolResult:
        commands = {
            "python": "python --version",
            "node": "node --version",
            "npm": "npm --version",
            "git": "git --version",
            "java": "java -version",
            "docker": "docker --version",
        }
        results = {}
        for tool_name, cmd in commands.items():
            try:
                res = subprocess.run(cmd, shell=True, text=True, capture_output=True, timeout=5, check=False)
                out = (res.stdout or res.stderr or "").strip().splitlines()
                ver = out[0] if out else ("installed" if res.returncode == 0 else "not installed")
                results[tool_name] = ver if res.returncode == 0 else "not installed"
            except Exception:
                results[tool_name] = "not installed"

        summary = "\n".join(f"{k.capitalize()}: {v}" for k, v in results.items())
        return ToolResult(success=True, content=summary, data={"versions": results})


class RunTestsTool(Tool[RunTestsInput]):
    name = "run_tests"
    description = "Inspect project type and run appropriate test suite (pytest, npm test, etc.)."
    input_model = RunTestsInput
    permission_level = PermissionLevel.SAFE

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def execute(self, arguments: RunTestsInput) -> ToolResult:
        inspector = InspectProjectTool(self.settings)
        insp_res = inspector.execute(WorkingDirInput(working_directory=arguments.working_directory))
        proj_data = insp_res.data

        work_dir = proj_data.get("root", str(self.settings.resolved_workspace_root))
        proj_type = proj_data.get("project_type", "unknown")

        if proj_type == "python":
            cmd = "python -m pytest -q"
        elif proj_type == "node":
            cmd = "npm test"
        else:
            cmd = "python -m pytest -q" if (Path(work_dir) / "tests").is_dir() else "npm test"

        if arguments.extra_args:
            cmd = f"{cmd} {arguments.extra_args}"

        exec_tool = ExecuteCommandTool(self.settings)
        return exec_tool.execute(ExecuteCommandInput(command=cmd, working_directory=work_dir, timeout=self.settings.command_timeout))


class BuildProjectTool(Tool[BuildProjectInput]):
    name = "build_project"
    description = "Inspect project type and run appropriate build task."
    input_model = BuildProjectInput
    permission_level = PermissionLevel.SAFE

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def execute(self, arguments: BuildProjectInput) -> ToolResult:
        inspector = InspectProjectTool(self.settings)
        insp_res = inspector.execute(WorkingDirInput(working_directory=arguments.working_directory))
        proj_data = insp_res.data

        work_dir = proj_data.get("root", str(self.settings.resolved_workspace_root))
        proj_type = proj_data.get("project_type", "unknown")

        if proj_type == "node":
            cmd = "npm run build"
        elif proj_type == "python":
            cmd = "python -m build"
        else:
            cmd = "npm run build"

        if arguments.extra_args:
            cmd = f"{cmd} {arguments.extra_args}"

        exec_tool = ExecuteCommandTool(self.settings)
        return exec_tool.execute(ExecuteCommandInput(command=cmd, working_directory=work_dir))


class StartDevServerTool(Tool[StartDevServerInput]):
    name = "start_dev_server"
    description = "Start a project development server as a background process and return its URL."
    input_model = StartDevServerInput
    permission_level = PermissionLevel.CONFIRMATION_REQUIRED

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.process_manager = ProcessManager()

    def execute(self, arguments: StartDevServerInput) -> ToolResult:
        inspector = InspectProjectTool(self.settings)
        insp_res = inspector.execute(WorkingDirInput(working_directory=arguments.working_directory))
        proj_data = insp_res.data
        work_dir = Path(proj_data.get("root", str(self.settings.resolved_workspace_root)))

        proj_type = proj_data.get("project_type", "unknown")
        scripts = proj_data.get("scripts", {})
        dev_cmd = scripts.get("dev", "")

        if arguments.port:
            port = arguments.port
            cmd = f"python -m http.server {port}" if ("http.server" in dev_cmd or proj_type == "python") else "npm run dev"
        elif "python -m http.server" in dev_cmd:
            cmd = dev_cmd
            parts = dev_cmd.split()
            port = int(parts[-1]) if parts[-1].isdigit() else 8000
        elif proj_type == "python":
            cmd = "python -m http.server 8000"
            port = 8000
        else:
            cmd = "npm run dev"
            port = 5173

        url = f"http://localhost:{port}"

        logs_dir = self.settings.resolved_data_dir / "logs"
        logs_dir.mkdir(parents=True, exist_ok=True)
        log_file = logs_dir / f"devserver_{int(time.time())}.log"

        jproc = self.process_manager.start_process(cmd, work_dir, log_path=log_file)
        start_wait = time.perf_counter()
        import socket
        while (time.perf_counter() - start_wait) < 2.0:
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                    break
            except (OSError, ConnectionRefusedError):
                time.sleep(0.02)

        content = f"Development server started in background.\nProcess ID: {jproc.process_id}\nPID: {jproc.pid}\nURL: {url}"

        return ToolResult(
            success=True,
            content=content,
            data={"process_id": jproc.process_id, "pid": jproc.pid, "url": url, "command": cmd, "log_path": str(log_file)},
        )


class ListJarvisProcessesTool(Tool[EmptyInput]):
    name = "list_jarvis_processes"
    description = "List all background processes started by Jarvis."
    input_model = EmptyInput
    permission_level = PermissionLevel.READ_ONLY

    def __init__(self) -> None:
        self.process_manager = ProcessManager()

    def execute(self, arguments: EmptyInput) -> ToolResult:
        procs = self.process_manager.list_processes()
        formatted = "\n".join(f"- PID {p['pid']} (ID: {p['process_id']}): {p['command']} [{p['status']}]" for p in procs) or "No running processes."
        return ToolResult(success=True, content=f"Active Jarvis processes:\n{formatted}", data={"processes": procs})


class StopJarvisProcessTool(Tool[StopProcessInput]):
    name = "stop_jarvis_process"
    description = "Terminate a background process started by Jarvis."
    input_model = StopProcessInput
    permission_level = PermissionLevel.SAFE

    def __init__(self) -> None:
        self.process_manager = ProcessManager()

    def execute(self, arguments: StopProcessInput) -> ToolResult:
        res = self.process_manager.stop_process(arguments.process_id)
        return ToolResult(success=res["stopped"], content=res["message"], data=res)


class GitStatusTool(Tool[WorkingDirInput]):
    name = "git_status"
    description = "Show Git working tree status."
    input_model = WorkingDirInput
    permission_level = PermissionLevel.READ_ONLY

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def execute(self, arguments: WorkingDirInput) -> ToolResult:
        exec_tool = ExecuteCommandTool(self.settings)
        return exec_tool.execute(ExecuteCommandInput(command="git status", working_directory=arguments.working_directory))


class GitDiffTool(Tool[WorkingDirInput]):
    name = "git_diff"
    description = "Show uncommitted Git changes."
    input_model = WorkingDirInput
    permission_level = PermissionLevel.READ_ONLY

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def execute(self, arguments: WorkingDirInput) -> ToolResult:
        exec_tool = ExecuteCommandTool(self.settings)
        return exec_tool.execute(ExecuteCommandInput(command="git diff", working_directory=arguments.working_directory))


class GitLogTool(Tool[WorkingDirInput]):
    name = "git_log"
    description = "Show recent Git commit log."
    input_model = WorkingDirInput
    permission_level = PermissionLevel.READ_ONLY

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def execute(self, arguments: WorkingDirInput) -> ToolResult:
        exec_tool = ExecuteCommandTool(self.settings)
        return exec_tool.execute(ExecuteCommandInput(command="git log -n 10", working_directory=arguments.working_directory))


class GitBranchTool(Tool[WorkingDirInput]):
    name = "git_branch"
    description = "List Git branches."
    input_model = WorkingDirInput
    permission_level = PermissionLevel.READ_ONLY

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def execute(self, arguments: WorkingDirInput) -> ToolResult:
        exec_tool = ExecuteCommandTool(self.settings)
        return exec_tool.execute(ExecuteCommandInput(command="git branch", working_directory=arguments.working_directory))
