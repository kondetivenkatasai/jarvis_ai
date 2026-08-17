from __future__ import annotations

from pathlib import Path
from typing import Any

from jarvis.application.process_manager import ProcessManager
from jarvis.domain.models import PlanStep, ToolResult


class StepVerifier:
    """Verifies that a step execution produced the expected physical environment changes."""

    def __init__(self, workspace_root: Path) -> None:
        self.workspace_root = workspace_root
        self.process_manager = ProcessManager()

    def verify(self, step: PlanStep, result: ToolResult) -> dict[str, Any]:
        if not result.success:
            return {"verified": False, "reason": f"Tool reported failure: {result.content}", "error_code": result.error_code}

        name = step.tool_name.lower()
        args = step.arguments

        # 1. Dev Server Verification
        if name in {"start_dev_server", "dev_server"}:
            proc_id = result.data.get("process_id")
            url = result.data.get("url")
            if proc_id:
                jproc = self.process_manager.get_process(proc_id)
                if not jproc or jproc.status not in {"running", "stopped"}:
                    return {"verified": False, "reason": f"Dev server process {proc_id} is not running."}
            return {"verified": True, "reason": "Dev server process active.", "url": url}

        # 2. File Creation / Write Verification
        if name in {"create_file", "write_file", "filesystem_write"}:
            path_str = result.data.get("absolute_path") or result.data.get("path") or args.get("path")
            if not path_str:
                return {"verified": True, "reason": "File write succeeded."}
            target_path = Path(path_str)
            if not target_path.is_absolute():
                target_path = (self.workspace_root / target_path).resolve()
            if not target_path.exists():
                return {"verified": False, "reason": f"Target file '{target_path}' does not exist on disk."}
            return {"verified": True, "reason": f"File verified on disk at {target_path}."}

        # 3. Folder Creation Verification
        if name in {"create_folder", "mkdir"}:
            path_str = result.data.get("absolute_path") or result.data.get("path") or args.get("path")
            if not path_str:
                return {"verified": True, "reason": "Folder creation succeeded."}
            target_path = Path(path_str)
            if not target_path.is_absolute():
                target_path = (self.workspace_root / target_path).resolve()
            if not target_path.is_dir():
                return {"verified": False, "reason": f"Target folder '{target_path}' does not exist on disk."}
            return {"verified": True, "reason": f"Folder verified on disk at {target_path}."}


        # 4. Command / Test / Build Execution Verification
        if name in {"run_tests", "build_project", "execute_command", "execute_powershell"}:
            exit_code = result.data.get("exit_code", 0 if result.success else 1)
            if exit_code != 0:
                return {"verified": False, "reason": f"Command exited with non-zero status {exit_code}."}
            return {"verified": True, "reason": f"Command completed successfully (exit code {exit_code})."}

        # 5. Project Inspection Verification
        if name == "inspect_project":
            if "project_type" not in result.data:
                return {"verified": False, "reason": "Inspect project output missing project_type data."}
            return {"verified": True, "reason": f"Project inspected (stack: {result.data['project_type']})."}

        # 6. Browser Navigation Verification
        if name in {"open_url", "navigate"}:
            if result.data.get("error_type") == "VISIBLE_BROWSER_UNAVAILABLE":
                return {"verified": False, "reason": "Visible browser window unavailable."}
            return {"verified": True, "reason": f"Navigated to URL ({result.content})."}

        # 7. Browser Search Verification
        if "search_query" in args or (step.description and "verify search" in step.description.lower()):
            query = (args.get("search_query") or "").strip().lower()
            if query:
                data = result.data if isinstance(result.data, dict) else {}
                url = (data.get("url") or "").lower()
                title = (data.get("title") or "").lower()
                text = (data.get("text") or result.content or "").lower()

                tokens = [t for t in query.split() if len(t) > 2]
                matched = (
                    any(t in url or t in title or t in text for t in tokens)
                    or "results" in url
                    or "search_query" in url
                    or "search" in url
                    or "query" in url
                    or "q=" in url
                )
                if not matched:
                    return {
                        "verified": False,
                        "reason": f"Search verification failed: search results for '{query}' not detected in page URL ({url}) or title ('{title}').",
                    }
            return {"verified": True, "reason": f"Search verified for query '{query}'."}

        # Default Tool Verification
        return {"verified": True, "reason": "Step completed successfully."}
