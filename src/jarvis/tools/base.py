from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

from jarvis.domain.models import PermissionLevel, ToolResult

InputT = TypeVar("InputT", bound=BaseModel)


class Tool(ABC, Generic[InputT]):
    name: str
    description: str
    input_model: type[InputT]
    permission_level: PermissionLevel

    @abstractmethod
    def execute(self, arguments: InputT) -> ToolResult:
        """Execute a validated tool call and always return a structured result."""

    def permission_for(self, arguments: InputT) -> PermissionLevel:
        return self.permission_level

    def parse_arguments(self, arguments: dict[str, Any]) -> InputT:
        return self.input_model.model_validate(arguments)
