from typing import Any

from jarvis.tools.base import Tool


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, Tool[Any]] = {}
        self._primary_tools: dict[str, Tool[Any]] = {}

    def register(self, tool: Tool[Any], aliases: list[str] | None = None) -> None:
        if tool.name in self._tools:
            raise ValueError(f"Tool already registered: {tool.name}")
        self._tools[tool.name] = tool
        self._primary_tools[tool.name] = tool
        if aliases:
            for alias in aliases:
                self._tools[alias] = tool

    def get(self, name: str) -> Tool[Any]:
        try:
            return self._tools[name]
        except KeyError as exc:
            raise KeyError(f"Unknown tool: {name}") from exc

    def names(self) -> list[str]:
        return sorted(self._tools)

    def definitions(self) -> list[dict[str, Any]]:
        """Structured, schema-backed tool catalog safe to send to a planning model."""
        return [
            {
                "name": name,
                "description": tool.description,
                "input_schema": tool.input_model.model_json_schema(),
                "permission_level": tool.permission_level.value,
            }
            for name, tool in sorted(self._primary_tools.items())
        ]
