from dataclasses import dataclass


@dataclass(frozen=True)
class AgentProfile:
    name: str
    purpose: str
    guidance: str


class AgentRouter:
    """Routes requests to focused specialist profiles without creating independent authority silos."""

    def __init__(self) -> None:
        self._profiles = {
            "general": AgentProfile("general", "General task coordination", "Be concise and safety-first."),
            "filesystem": AgentProfile("filesystem", "Workspace file operations", "Prefer workspace tools; never assume paths outside the workspace."),
            "research": AgentProfile("research", "Web research and factual inquiry", "Distinguish sources from conclusions and organize findings clearly."),
            "researcher": AgentProfile("research", "Web research and factual inquiry", "Distinguish sources from conclusions and organize findings clearly."),
            "browser": AgentProfile("browser", "Browser web navigation and DOM interaction", "Interact safely with web pages and maintain DOM context."),
            "coder": AgentProfile("coder", "Code generation and workspace implementation", "Write clean, robust code adhering to repository architecture."),
            "debugger": AgentProfile("debugger", "Error diagnosis and bug fixing", "Analyze error logs, trace root causes, and verify fixes thoroughly."),
            "writer": AgentProfile("writer", "Content creation and document composition", "Produce clear, well-structured text and documentation."),
            "system": AgentProfile("system", "Local command execution and system operations", "Use terminal execution only when necessary and minimize command scope."),
        }

    def get_profile(self, name: str) -> AgentProfile:
        return self._profiles.get(name, self._profiles["general"])

    def route(self, command: str) -> AgentProfile:
        text = command.lower().strip()
        if any(word in text for word in ("debug", "fix error", "fix bug", "traceback", "exception", "failing test")):
            return self._profiles["debugger"]
        if any(word in text for word in ("code", "write script", "implement", "refactor", "create module", "function")):
            return self._profiles["coder"]
        if any(word in text for word in ("write essay", "draft doc", "summarize report", "write readme", "compose")):
            return self._profiles["writer"]
        if text.startswith(("read ", "write ", "list ", "dir ")) and not any(k in text for k in ("read page", "read the page")):
            return self._profiles["filesystem"]
        if text.startswith("search ") or any(k in text for k in ("google", "youtube", "github", "reddit", "http://", "https://", "browser", "website")):
            return self._profiles["browser"] if "open" in text or "click" in text else self._profiles["research"]
        if any(word in text for word in ("command", "terminal", "powershell", "cmd ")):
            return self._profiles["system"]
        return self._profiles["general"]
