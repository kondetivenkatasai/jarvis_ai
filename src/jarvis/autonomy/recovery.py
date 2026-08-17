from __future__ import annotations

import logging
from typing import Any

from jarvis.domain.models import FailureType, PermissionLevel, PlanStep, ToolResult
from jarvis.orchestrator.failure import FailureClassifier
from jarvis.planning.planner import Planner

logger = logging.getLogger("jarvis.autonomy.recovery")


class AdaptiveRecoveryPlanner:
    """Adaptive failure classification, recovery strategy selection, and replan generation."""

    def __init__(self, planner: Planner, max_replans: int = 3) -> None:
        self.planner = planner
        self.max_replans = max_replans

    def classify_failure(self, target: ToolResult | Exception | str) -> FailureType:
        return FailureClassifier.classify(target)

    def is_retriable(self, failure_type: FailureType, level: PermissionLevel | str = PermissionLevel.SAFE) -> bool:
        return FailureClassifier.is_retriable(failure_type, level)

    def is_recoverable(self, failure_type: FailureType) -> bool:
        return FailureClassifier.is_recoverable(failure_type)

    def generate_recovery_plan(
        self,
        command: str,
        failed_step: PlanStep,
        failure_type: FailureType,
        error_reason: str,
        available_tools: list[dict[str, Any]],
        execution_history: list[dict[str, Any]],
        conversation_context: list[str],
        current_replans: int,
    ) -> list[PlanStep] | None:
        if current_replans >= self.max_replans:
            logger.warning("MAX_REPLANS_REACHED count=%d limit=%d", current_replans, self.max_replans)
            return None

        if not self.is_recoverable(failure_type):
            logger.info("NON_RECOVERABLE_FAILURE failure_type=%s", failure_type.value)
            return None

        # Build replan prompt avoiding identical failed tool and parameters
        revised = self.planner.replan(
            command=command,
            available_tools=available_tools,
            execution_history=execution_history,
            failure_reason=error_reason,
            conversation_context=conversation_context,
        )

        if not revised or not revised.steps:
            return None

        # Check if revised steps are identical to failed step signature to prevent replan loop
        first_revised = revised.steps[0]
        if first_revised.tool_name == failed_step.tool_name and first_revised.arguments == failed_step.arguments:
            logger.warning("REPETITIVE_FAILED_PLAN_DETECTED tool=%s", failed_step.tool_name)
            return None

        return revised.steps
