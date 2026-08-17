from dataclasses import dataclass
from enum import StrEnum


class RequestIntent(StrEnum):
    NORMAL_LLM = "NORMAL_LLM"
    WEB_SEARCH = "WEB_SEARCH"
    TOOL_ACTION = "TOOL_ACTION"
    BROWSER_SITE_SEARCH = "BROWSER_SITE_SEARCH"
    AUTONOMOUS_GOAL = "AUTONOMOUS_GOAL"
    MEMORY_QUERY = "MEMORY_QUERY"


TARGET_SITE_DOMAINS = {
    "youtube": "https://www.youtube.com",
    "github": "https://github.com",
    "google": "https://www.google.com",
    "reddit": "https://www.reddit.com",
    "wikipedia": "https://www.wikipedia.org",
    "amazon": "https://www.amazon.com",
    "linkedin": "https://www.linkedin.com",
    "x": "https://x.com",
    "twitter": "https://x.com",
    "instagram": "https://www.instagram.com",
    "facebook": "https://www.facebook.com",
    "stackoverflow": "https://stackoverflow.com",
    "stack overflow": "https://stackoverflow.com",
    "gmail": "https://mail.google.com",
    "google maps": "https://maps.google.com",
    "google drive": "https://drive.google.com",
    "discord": "https://discord.com",
    "spotify": "https://open.spotify.com",
}


def parse_target_site_search(command: str) -> tuple[str | None, str | None]:
    """Parse command into (site_key, search_query) if it is a target-site search request."""
    text = command.strip()
    lowered = text.lower()

    explicit_web = ("search the web", "search web", "web search", "online search", "duckduckgo", "find online")
    if any(phrase in lowered for phrase in explicit_web):
        return None, None

    import re

    for site_key in TARGET_SITE_DOMAINS:
        if site_key in lowered:
            pattern1 = r"(?:open|go to|visit|launch)\s+" + re.escape(site_key) + r".*?(?:and\s+)?(?:search|find|look for|look up)\s+(?:for\s+)?(.+)"
            m1 = re.search(pattern1, text, re.IGNORECASE)
            if m1:
                query = m1.group(1).strip()
                for tr in (", and then", " and then", ", then", " then", " and click", ", click", " click", ", open ", " open ", ", and open", " and open", ", and tell", " and tell", ", tell", " tell"):
                    idx = query.lower().find(tr)
                    if idx != -1:
                        query = query[:idx].strip()
                if query:
                    query = query.rstrip(" .?")
                    return site_key, query

            pattern2 = r"(?:search|find|look for|look up)\s+(?:on\s+)?(?:the\s+)?" + re.escape(site_key) + r"\s+(?:for\s+)?(.+)"
            m2 = re.search(pattern2, text, re.IGNORECASE)
            if m2:
                query = m2.group(1).strip()
                for tr in (", and then", " and then", ", then", " then", " and click", ", click", " click", ", open ", " open ", ", and open", " and open", ", and tell", " and tell", ", tell", " tell"):
                    idx = query.lower().find(tr)
                    if idx != -1:
                        query = query[:idx].strip()
                if query:
                    query = query.rstrip(" .?")
                    return site_key, query

            pattern3 = r"(?:search|find|look for|look up)\s+(?:for\s+)?(.+?)\s+(?:on|in|at)\s+" + re.escape(site_key)
            m3 = re.search(pattern3, text, re.IGNORECASE)
            if m3:
                query = m3.group(1).strip()
                if query:
                    query = query.rstrip(" .?")
                    return site_key, query

    return None, None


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
            "desktop": AgentProfile("desktop", "Universal Windows application and desktop automation", "Interact safely with Windows application windows using UI Automation."),
        }

    def get_profile(self, name: str) -> AgentProfile:
        return self._profiles.get(name, self._profiles["general"])

    def classify_intent(self, command: str) -> RequestIntent:
        """Classify user request into RequestIntent (NORMAL_LLM, WEB_SEARCH, TOOL_ACTION, BROWSER_SITE_SEARCH, AUTONOMOUS_GOAL, MEMORY_QUERY)."""
        text = command.strip()
        lowered = text.lower()

        # 1. BROWSER SITE SEARCH (Site-specific browser searches)
        site_key, _ = parse_target_site_search(command)
        if site_key:
            return RequestIntent.BROWSER_SITE_SEARCH

        # 2. AUTONOMOUS GOAL (Multi-step complex autonomous workflows)
        autonomous_indicators = (" inspect ", " then ", " and if ", "only if ", "and start ", "and fix ", "click google", "click result", "second result", "first result")
        if any(ind in f" {lowered} " for ind in autonomous_indicators) or (lowered.startswith("inspect ") and ("test" in lowered or "server" in lowered)) or ("open chrome" in lowered and "click" in lowered):
            return RequestIntent.AUTONOMOUS_GOAL

        # 3. WEB SEARCH (Current, latest, news, versions, weather, explicit web query, docs)
        web_indicators = (
            "latest", "current", "today", "recently", "news", "official docs", "official documentation",
            "documentation", "docs", "current price", "current version", "current weather", "current status",
            "recent events", "search the web", "search web", "web search", "weather", "temperature",
            "forecast", "rain", "hyd", "hyderabad", "price of"
        )
        if any(w in lowered for w in web_indicators) or lowered.startswith(("search for ", "find the ", "find official ")):
            return RequestIntent.WEB_SEARCH

        # 3. MEMORY QUERY (Explicit memory actions with user pronouns / memory keys)
        mem_terms = ("my name", "my project", "my preference", "stored preferences", "remember that", "remember my", "forget memory", "show my memories", "list memories")
        if any(m in lowered for m in mem_terms) or (lowered.startswith(("what is my ", "what's my ", "where is my "))):
            return RequestIntent.MEMORY_QUERY

        # 4. TOOL ACTION (Explicit computer actions)
        action_prefixes = ("open ", "launch ", "create ", "delete ", "mkdir ", "write file", "read file", "take screenshot", "run pytest", "run test", "git ", "npm ")
        if any(lowered.startswith(p) for p in action_prefixes) or "calculator" in lowered or "notepad" in lowered or "click " in lowered:
            return RequestIntent.TOOL_ACTION

        # 5. NORMAL LLM (General knowledge, explanations, technical concepts)
        return RequestIntent.NORMAL_LLM

    def route(self, command: str) -> AgentProfile:
        text = command.lower().strip()
        intent = self.classify_intent(command)
        if intent == RequestIntent.BROWSER_SITE_SEARCH:
            return self._profiles["browser"]
        if intent == RequestIntent.WEB_SEARCH:
            return self._profiles["research"]
        if any(word in text for word in ("debug", "fix error", "fix bug", "traceback", "exception", "failing test")):
            return self._profiles["debugger"]
        if any(word in text for word in ("code", "write script", "implement", "refactor", "create module", "function")):
            return self._profiles["coder"]
        if any(word in text for word in ("write essay", "draft doc", "summarize report", "write readme", "compose")):
            return self._profiles["writer"]
        if any(word in text for word in ("open notepad", "open calculator", "open vs code", "open file explorer", "open paint", "ui element")):
            return self._profiles["desktop"]
        if text.startswith(("read ", "write ", "list ", "dir ")) and not any(k in text for k in ("read page", "read the page", "read app", "read notepad")):
            return self._profiles["filesystem"]
        if text.startswith("search ") or any(k in text for k in ("google", "youtube", "github", "reddit", "http://", "https://", "browser", "website")):
            return self._profiles["browser"] if "open" in text or "click" in text else self._profiles["research"]
        if any(word in text for word in ("command", "terminal", "powershell", "cmd ")):
            return self._profiles["system"]
        return self._profiles["general"]
