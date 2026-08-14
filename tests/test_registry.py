import pytest
from pydantic import BaseModel

from jarvis.domain.models import PermissionLevel, ToolResult
from jarvis.tools.base import Tool
from jarvis.tools.registry import ToolRegistry


class Input(BaseModel):
    value: str


class ExampleTool(Tool[Input]):
    name = "example"
    description = "example"
    input_model = Input
    permission_level = PermissionLevel.SAFE

    def execute(self, arguments: Input) -> ToolResult:
        return ToolResult(success=True, content=arguments.value)


def test_registry_registers_and_rejects_duplicates() -> None:
    registry = ToolRegistry()
    registry.register(ExampleTool())
    assert registry.get("example").name == "example"
    with pytest.raises(ValueError):
        registry.register(ExampleTool())
