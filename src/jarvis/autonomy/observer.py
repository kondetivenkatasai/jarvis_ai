from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from jarvis.domain.models import PlanStep, ToolResult
from jarvis.orchestrator.verifier import StepVerifier

logger = logging.getLogger("jarvis.autonomy.observer")


class ObservationVerifier:
    """Collects physical execution evidence across domain subsystems and verifies step completion."""

    def __init__(self, workspace_root: Path) -> None:
        self.verifier = StepVerifier(workspace_root)

    def observe_and_verify(self, step: PlanStep, result: ToolResult) -> dict[str, Any]:
        evidence = self.collect_evidence(step, result)
        verification = self.verifier.verify(step, result)
        verification["evidence"] = evidence
        return verification

    def collect_evidence(self, step: PlanStep, result: ToolResult) -> dict[str, Any]:
        evidence: dict[str, Any] = {
            "tool_name": step.tool_name,
            "success": result.success,
            "error_code": result.error_code,
            "content": result.content,
            "data": result.data or {},
        }

        # Terminal/Dev tool evidence
        if step.agent == "developer" or "command" in step.tool_name or "test" in step.tool_name:
            evidence["exit_code"] = result.data.get("exit_code", 0 if result.success else 1)
            evidence["stdout"] = result.data.get("stdout", "")
            evidence["stderr"] = result.data.get("stderr", "")

        # Dev server evidence
        if "server" in step.tool_name:
            evidence["process_id"] = result.data.get("process_id")
            evidence["port"] = result.data.get("port")
            evidence["url"] = result.data.get("url")

        # Browser evidence
        if step.agent == "browser" or "browser" in step.tool_name or "url" in step.tool_name:
            evidence["url"] = result.data.get("url")
            evidence["title"] = result.data.get("title")
            evidence["page_state"] = result.data.get("page_state", "active" if result.success else "failed")

        # Desktop evidence
        if step.agent == "windows" or "app" in step.tool_name or "folder" in step.tool_name:
            evidence["pid"] = result.data.get("pid")
            evidence["hwnd"] = result.data.get("hwnd")
            evidence["path"] = result.data.get("path") or result.data.get("absolute_path")

        return evidence
