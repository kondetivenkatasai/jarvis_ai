from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from jarvis.domain.models import PermissionLevel, TaskState


class Goal(BaseModel):
    """Structured representation of an autonomous user goal."""

    original_request: str
    normalized_goal: str
    objective: str
    constraints: list[str] = Field(default_factory=list)
    success_criteria: list[str] = Field(default_factory=list)
    context: dict[str, Any] = Field(default_factory=dict)
    relevant_memory: list[dict[str, Any]] = Field(default_factory=list)
    required_capabilities: list[str] = Field(default_factory=list)
    risk_level: PermissionLevel = PermissionLevel.SAFE
    deadline: datetime | None = None
    state: TaskState = TaskState.PLANNING
    is_complex: bool = False


class GoalAnalyzer:
    """Parses raw user requests into structured Goal models and classifies workflow complexity."""

    @staticmethod
    def analyze(request: str) -> Goal:
        req = request.strip()
        lowered = req.lower()

        # Determine complexity
        complexity_indicators = (
            " open ",
            " run ",
            " search ",
            " inspect ",
            " remember ",
        )
        is_complex = any(ind in lowered for ind in (" then ", "if ", "only if", "and if")) or (
            sum(1 for ind in complexity_indicators if ind in lowered) > 1
        )

        objective = req
        constraints: list[str] = []
        success_criteria: list[str] = []
        required_caps: set[str] = set()

        if "only if" in lowered:
            parts = req.split("only if", 1)
            constraints.append(f"Condition: only if {parts[1].strip()}")

        if "inspect" in lowered or "check" in lowered:
            required_caps.add("developer")
            success_criteria.append("Project stack inspected.")

        if "test" in lowered:
            required_caps.add("developer")
            success_criteria.append("Tests completed successfully.")

        if "server" in lowered or "dev_server" in lowered:
            required_caps.add("developer")
            required_caps.add("process_manager")
            success_criteria.append("Development server active and listening.")

        if "browser" in lowered or "chrome" in lowered or "youtube" in lowered or "http" in lowered:
            required_caps.add("browser")
            success_criteria.append("Browser navigation/action completed.")

        if "notepad" in lowered or "calculator" in lowered or "folder" in lowered:
            required_caps.add("windows")
            success_criteria.append("Desktop application or folder opened.")

        if "remember" in lowered or "recall" in lowered or "forget" in lowered:
            required_caps.add("memory")
            success_criteria.append("Memory record processed.")

        if not success_criteria:
            success_criteria.append("Task step execution completed.")

        return Goal(
            original_request=req,
            normalized_goal=req.strip().capitalize(),
            objective=objective,
            constraints=constraints,
            success_criteria=success_criteria,
            required_capabilities=sorted(required_caps),
            risk_level=PermissionLevel.SAFE,
            state=TaskState.PLANNING,
            is_complex=is_complex,
        )
