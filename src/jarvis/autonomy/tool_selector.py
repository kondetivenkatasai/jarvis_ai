from __future__ import annotations

import logging

from jarvis.tools.registry import ToolRegistry

logger = logging.getLogger("jarvis.autonomy.tool_selector")


class ToolSelector:
    """Dynamic tool and specialist selector using tool catalog metadata and capability schemas."""

    def __init__(self, registry: ToolRegistry) -> None:
        self.registry = registry

    def select_specialist(self, tool_name: str) -> str:
        """Map a tool to its primary domain specialist."""
        tool_name_lower = tool_name.lower()
        if any(kw in tool_name_lower for kw in ("browser", "page", "tab", "url", "navigate")):
            return "browser"
        if any(kw in tool_name_lower for kw in ("command", "powershell", "test", "build", "inspect", "git", "dev_server")):
            return "developer"
        if any(kw in tool_name_lower for kw in ("memory", "remember", "recall", "forget")):
            return "memory"
        return "windows"

    def match_tools_for_capabilities(self, capabilities: list[str]) -> list[str]:
        """Return registered tool names matching specified required capabilities."""
        all_tools = self.registry.definitions()
        matched: set[str] = set()

        for cap in capabilities:
            cap_lower = cap.lower()
            for tdef in all_tools:
                tname = tdef["name"].lower()
                desc = (tdef.get("description") or "").lower()

                if cap_lower == "browser" and ("browser" in tname or "page" in desc or "url" in desc):
                    matched.add(tdef["name"])
                elif cap_lower == "developer" and ("test" in tname or "command" in tname or "inspect" in tname or "build" in desc):
                    matched.add(tdef["name"])
                elif cap_lower == "windows" and ("app" in tname or "folder" in tname or "file" in tname or "desktop" in desc):
                    matched.add(tdef["name"])
                elif cap_lower == "memory" and ("memory" in tname or "remember" in tname or "recall" in tname):
                    matched.add(tdef["name"])

        return sorted(matched)
