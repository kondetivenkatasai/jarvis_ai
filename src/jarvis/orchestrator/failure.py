from __future__ import annotations

import subprocess

from jarvis.domain.models import FailureType, PermissionLevel, ToolResult


class FailureClassifier:
    """Classifies errors into structured FailureType enum instances and determines retriability."""

    @staticmethod
    def classify(target: ToolResult | Exception | str) -> FailureType:
        if isinstance(target, Exception):
            if isinstance(target, subprocess.TimeoutExpired):
                return FailureType.TIMEOUT
            if isinstance(target, PermissionError):
                return FailureType.PERMISSION_DENIED
            if isinstance(target, (ValueError, TypeError)):
                return FailureType.VALIDATION_ERROR
            msg = str(target).lower()
            if "browser" in msg or "playwright" in msg:
                return FailureType.BROWSER_ERROR
            if "timeout" in msg:
                return FailureType.TIMEOUT
            if "permission" in msg or "denied" in msg:
                return FailureType.PERMISSION_DENIED
            return FailureType.UNKNOWN_ERROR

        if isinstance(target, str):
            lowered = target.lower()
            if "permission" in lowered or "denied" in lowered:
                return FailureType.PERMISSION_DENIED
            if "timeout" in lowered or "timed out" in lowered:
                return FailureType.TIMEOUT
            if "browser" in lowered or "playwright" in lowered:
                return FailureType.BROWSER_ERROR
            if "process" in lowered:
                return FailureType.PROCESS_ERROR
            if "cancel" in lowered:
                return FailureType.USER_CANCELLED
            return FailureType.TOOL_ERROR


        # ToolResult
        code = (target.error_code or "").lower()
        content = target.content.lower()

        if code in {"permission_denied", "sensitive_memory_rejected"} or "permission" in content or "denied" in content or "credentials" in content or "passwords" in content:
            return FailureType.PERMISSION_DENIED
        if code in {"timeout", "timed_out"} or "timed out" in content:
            return FailureType.TIMEOUT
        if code in {"invalid_directory", "invalid_arguments", "validation_error"} or "invalid" in content:
            return FailureType.VALIDATION_ERROR
        if code == "dependency_failed" or "dependency" in content:
            return FailureType.DEPENDENCY_FAILED
        if code in {"visible_browser_unavailable", "browser_error"} or "browser" in content or "playwright" in content:
            return FailureType.BROWSER_ERROR
        if code in {"process_error", "process_failed"} or "process" in content:
            return FailureType.PROCESS_ERROR
        if code == "user_cancelled" or "cancelled" in content:
            return FailureType.USER_CANCELLED
        if "http" in content or "connection" in content:
            return FailureType.EXTERNAL_SERVICE_ERROR

        return FailureType.TOOL_ERROR

    @staticmethod
    def is_retriable(failure: FailureType, level: PermissionLevel | str = PermissionLevel.SAFE) -> bool:
        level_str = level.value if isinstance(level, PermissionLevel) else str(level)
        if level_str in {"high_risk", "blocked", "dangerous"}:
            return False

        non_retriable = {
            FailureType.PERMISSION_DENIED,
            FailureType.USER_CANCELLED,
            FailureType.VALIDATION_ERROR,
            FailureType.DEPENDENCY_FAILED,
        }
        return failure not in non_retriable

    @staticmethod
    def is_recoverable(failure: FailureType) -> bool:
        """Determines if a failure type warrants dynamic replanning."""
        non_recoverable = {
            FailureType.PERMISSION_DENIED,
            FailureType.USER_CANCELLED,
            FailureType.VALIDATION_ERROR,
            FailureType.DEPENDENCY_FAILED,
        }
        return failure not in non_recoverable
