from __future__ import annotations

from typing import Protocol

from jarvis.domain.models import PermissionLevel
from jarvis.security.command_validator import CommandValidator


class ConfirmationRequester(Protocol):
    def __call__(self, message: str) -> bool: ...


class PermissionDenied(Exception):
    pass


class PermissionManager:
    """Central authority for permission decisions; tools never prompt directly."""

    def __init__(self, requester: ConfirmationRequester | None = None) -> None:
        self._requester = requester

    def authorize(self, level: PermissionLevel, action: str) -> bool:
        if level in {PermissionLevel.READ_ONLY, PermissionLevel.SAFE}:
            return True
        if level == PermissionLevel.BLOCKED:
            return False
        if self._requester is None:
            return False
        try:
            return self._requester(f"Jarvis requests permission to {action}. Continue? [y/N] ")
        except (EOFError, KeyboardInterrupt):
            return False


def classify_terminal_command(command: str) -> PermissionLevel:
    """Classify terminal/shell commands into security tiers using CommandValidator."""
    return CommandValidator.classify(command)

