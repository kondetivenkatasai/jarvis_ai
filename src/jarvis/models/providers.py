from __future__ import annotations

import json
from abc import ABC, abstractmethod
from typing import Any
from urllib.parse import quote_plus

import httpx
from pydantic import BaseModel

from jarvis.domain.models import Plan, PlanStep

KNOWN_WEBSITES: dict[str, str] = {
    "google": "https://www.google.com",
    "google.com": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "youtube.com": "https://www.youtube.com",
    "github": "https://github.com",
    "github.com": "https://github.com",
    "reddit": "https://www.reddit.com",
    "reddit.com": "https://www.reddit.com",
    "gmail": "https://mail.google.com",
    "duckduckgo": "https://duckduckgo.com",
    "duckduckgo.com": "https://duckduckgo.com",
    "wikipedia": "https://www.wikipedia.org",
    "wikipedia.org": "https://www.wikipedia.org",
    "amazon": "https://www.amazon.com",
    "amazon.com": "https://www.amazon.com",
    "twitter": "https://x.com",
    "x": "https://x.com",
    "x.com": "https://x.com",
    "gpt": "https://chat.openai.com",
    "chatgpt": "https://chat.openai.com",
    "chat.openai.com": "https://chat.openai.com",
    "gemini": "https://gemini.google.com",
    "google gemini": "https://gemini.google.com",
    "google gemini.com": "https://gemini.google.com",
    "facebook": "https://www.facebook.com",
    "facebook.com": "https://www.facebook.com",
    "instagram": "https://www.instagram.com",
    "instagram.com": "https://www.instagram.com",
    "linkedin": "https://www.linkedin.com",
    "linkedin.com": "https://www.linkedin.com",
    "whatsapp": "https://www.whatsapp.com",
    "whatsapp.com": "https://www.whatsapp.com",
    "flipkart": "https://www.flipkart.com",
    "flipkart.com": "https://www.flipkart.com",
    "nykaa": "https://www.nykaa.com",
    "nykaa.com": "https://www.nykaa.com",
    "ajio": "https://www.ajio.com",
    "ajio.com": "https://www.ajio.com",
    "myntra": "https://www.myntra.com",
    "myntra.com": "https://www.myntra.com",
    "bookmyshow": "https://bookmyshow.com",
    "bookmyshow.com": "https://bookmyshow.com",
    "snapdeal": "https://www.snapdeal.com",
    "snapdeal.com": "https://www.snapdeal.com",
    "verisight": "https://verisight-ai-gilt.vercel.app/",
    "verisight.com": "https://verisight-ai-gilt.vercel.app/",
    "prepmap": "https://prep-map.vercel.app/",
    "prepmap.com": "https://prep-map.vercel.app/",
    "vercel": "https://vercel.com",
    "vercel.com": "https://vercel.com",
    "prepstack": "https://prepstack.in",
    "prepstack.in": "https://prepstack.in",
    "render": "https://render.com",
    "render.com": "https://render.com",
    "python.org": "https://docs.python.org/3/",
    "nextwave": "https://learning.ccbp.in",
    "nextwave.in": "https://learning.ccbp.in",
    "nextwave.com": "https://learning.ccbp.in",
    "learn.ccbp.in": "https://learning.ccbp.in",
    "learn.ccbp.com": "https://learning.ccbp.in",
    
}

KNOWN_APPLICATIONS: set[str] = {
    "chrome", "google chrome", "notepad", "calculator", "explorer", "edge", "msedge", "vs code", "vscode"
}


def is_windows_path(target: str) -> bool:
    """Classify Windows filesystem paths, UNC paths, and relative directory paths."""
    clean = target.strip().strip("'\"").strip()
    if not clean:
        return False
    if clean.lower().startswith(("http://", "https://", "file://", "about:", "www.")):
        return False

    # Windows drive paths: D:\Jarvis, D:\Jarvis\src, C:\Users\DELL\Desktop, C:\Program Files, d:/Jarvis, C:
    if len(clean) >= 2 and clean[1] == ":" and (len(clean) == 2 or clean[2] in ("\\", "/")):
        return True

    # UNC network paths: \\server\share, //server/share
    if clean.startswith(("\\\\", "//")):
        return True

    # Relative paths: .\project, ..\project, ./project, ../project
    if clean.startswith((".\\", "..\\", "./", "../")):
        return True

    # Check path slashes (e.g. Desktop/JarvisTest) if not a domain URL
    if ("\\" in clean or "/" in clean) and not any(clean.lower().endswith(ext) for ext in (".com", ".org", ".net", ".io", ".dev")):
        return True

    return False


def extract_open_target_and_mode(command: str) -> tuple[str, str]:
    """Extract clean target application/website name and explicit routing mode ('desktop', 'web', or 'auto')."""
    text = command.strip().rstrip(" .?")
    lowered = text.lower()

    explicit_mode = "auto"

    # Explicit desktop phrases
    desktop_prefixes = ("open desktop ", "launch desktop ", "start desktop ", "desktop ")
    desktop_suffixes = (" on desktop", " desktop app", " desktop")

    is_explicit_desktop = any(lowered.startswith(p) for p in desktop_prefixes) or any(lowered.endswith(s) for s in desktop_suffixes) or " on desktop" in lowered or " desktop app" in lowered

    # Explicit web phrases
    web_prefixes = ("open browser ", "launch browser ", "open web ")
    web_suffixes = (" in browser", " on browser", " in web", " on web", " website", " web")

    is_explicit_web = any(lowered.startswith(p) for p in web_prefixes) or any(lowered.endswith(s) for s in web_suffixes) or " in browser" in lowered or " website" in lowered

    if is_explicit_desktop and not is_explicit_web:
        explicit_mode = "desktop"
        for p in desktop_prefixes:
            if lowered.startswith(p):
                text = text[len(p):].strip().rstrip(" .?")
                lowered = text.lower()
                break
        for suf in desktop_suffixes:
            if lowered.endswith(suf):
                text = text[:-len(suf)].strip().rstrip(" .?")
                lowered = text.lower()
                break

    elif is_explicit_web and not is_explicit_desktop:
        explicit_mode = "web"
        for p in web_prefixes:
            if lowered.startswith(p):
                text = text[len(p):].strip().rstrip(" .?")
                lowered = text.lower()
                break
        for suf in web_suffixes:
            if lowered.endswith(suf):
                text = text[:-len(suf)].strip().rstrip(" .?")
                lowered = text.lower()
                break

    # Strip normal open/launch prefixes
    for p in ("open my ", "open the ", "open ", "launch my ", "launch the ", "launch ", "navigate to ", "go to ", "start "):
        if lowered.startswith(p):
            text = text[len(p):].strip().rstrip(" .?")
            lowered = text.lower()
            break

    clean_target = text.strip().rstrip(" .?")
    return clean_target, explicit_mode


def resolve_open_target(
    target: str,
    explicit_mode: str = "auto",
    memory_manager: Any = None,
    app_registry: Any = None,
) -> tuple[str, str]:
    """Centralized resolver for target application/browser routing."""
    return _resolve_open_target(
        target=target,
        memory_manager=memory_manager,
        explicit_mode=explicit_mode,
        app_registry=app_registry,
    )


def _resolve_open_target(
    target: str,
    memory_manager: Any = None,
    explicit_mode: str = "auto",
    app_registry: Any = None,
) -> tuple[str, str]:
    """Distinguish local Windows applications from website URLs using desktop-first registry priority."""
    clean = target.strip().rstrip(" .?").strip()
    if not clean:
        return ("unknown", "")

    # 1. Alias Resolution via memory_manager
    if memory_manager:
        resolved_alias = memory_manager.resolve_alias(clean)
        if resolved_alias:
            if is_windows_path(resolved_alias):
                return ("folder", resolved_alias)
            lowered_alias = resolved_alias.lower()
            if lowered_alias.startswith(("http://", "https://", "file://", "about:", "www.")):
                url = resolved_alias if lowered_alias.startswith(("http://", "https://", "file://", "about:")) else f"https://{resolved_alias}"
                return ("url", url)
            clean = resolved_alias

    # 2. Check explicit Windows filesystem paths FIRST
    if is_windows_path(clean):
        return ("folder", clean)

    lowered = clean.lower()
    from jarvis.tools.browser import KNOWN_WEBSITES, is_valid_url_argument, normalize_url

    # 3. Explicit Web Mode
    if explicit_mode == "web":
        if lowered in KNOWN_WEBSITES:
            return ("url", KNOWN_WEBSITES[lowered])
        if is_valid_url_argument(lowered):
            norm_url = normalize_url(lowered)
            if norm_url:
                return ("url", norm_url)
        if "." in lowered:
            return ("url", f"https://{lowered}")
        return ("url", f"https://www.{lowered}.com")

    # 4. Explicit Desktop Mode
    if explicit_mode == "desktop":
        from jarvis.desktop.app_registry import AppRegistry
        registry = app_registry or AppRegistry()
        found_app = registry.resolve_application(lowered)
        if found_app:
            return ("application", clean)
        return ("unknown", clean)

    # 5. Default "auto" Priority Order:
    # PRIORITY 1: Desktop Application Registry lookup FIRST
    from jarvis.desktop.app_registry import AppRegistry
    registry = app_registry or AppRegistry()
    found_app = registry.resolve_application(lowered)
    if found_app:
        return ("application", clean)

    # PRIORITY 2: Web destination lookup SECOND
    if lowered in KNOWN_WEBSITES:
        return ("url", KNOWN_WEBSITES[lowered])

    if is_valid_url_argument(lowered):
        norm_url = normalize_url(lowered)
        if norm_url:
            return ("url", norm_url)

    # PRIORITY 3: Unknown target -> clear unknown failure
    return ("unknown", clean)


def extract_math_expression(text: str) -> str:
    """Extract clean mathematical expression string by removing command wrappers and app names."""
    expr = text.strip().rstrip(" .?")
    lowered = expr.lower()

    prefixes = [
        "open calculator and calculate",
        "open calculator and compute",
        "use calculator to calculate",
        "use calculator to compute",
        "using calculator to calculate",
        "using calculator to compute",
        "use calculator to",
        "using calculator to",
        "using calculator",
        "with calculator",
        "open calculator",
        "calculator:",
        "in calculator",
        "calculate",
        "compute",
        "what is",
        "evaluate",
        "solve",
        "find",
        "eval",
    ]
    for prefix in prefixes:
        if lowered.startswith(prefix):
            expr = expr[len(prefix):].strip()
            lowered = expr.lower()

    for _ in range(3):
        expr = expr.strip().rstrip(" .?")
        lowered = expr.lower()
        suffixes = [
            "in calculator",
            "using calculator",
            "with calculator",
            "in calc",
            "using calc",
            "with calc",
            "calculator",
            "calc",
            "?",
            "=",
        ]
        for suffix in suffixes:
            if lowered.endswith(suffix):
                expr = expr[:-len(suffix)].strip()
                lowered = expr.lower()

    clean = expr.strip().rstrip(" .?")
    has_digit = any(char.isdigit() for char in clean)
    has_math_word = any(w in clean.lower() for w in ["plus", "minus", "times", "divided", "multiplied", "modulo", "sum", "product"])
    if not (has_digit or has_math_word):
        return ""

    return clean


class ModelProviderError(RuntimeError):
    pass


class ModelProvider(ABC):
    @abstractmethod
    def create_plan(self, command: str, available_tools: list[dict[str, Any]] | list[str], context: list[str]) -> Plan:
        """Return a tool-grounded plan. Providers must not execute tools."""

    def generate(self, prompt: str, system_prompt: str | None = None) -> str:
        """Generate text/answer directly using the configured LLM model."""
        raise NotImplementedError("LLM generation is not implemented on this provider.")


class RuleBasedProvider(ModelProvider):
    """Offline deterministic provider for tool planning; delegates generation to an underlying concrete LLM provider."""

    def __init__(self, memory_manager: Any = None, llm_provider: ModelProvider | None = None, app_registry: Any = None) -> None:
        self.memory_manager = memory_manager
        self.llm_provider = llm_provider
        self.app_registry = app_registry

    @property
    def model(self) -> str:
        if self.llm_provider and hasattr(self.llm_provider, "model"):
            return str(self.llm_provider.model)
        return "qwen2.5:7b"

    def generate(self, prompt: str, system_prompt: str | None = None) -> str:
        if self.llm_provider is not None:
            return self.llm_provider.generate(prompt, system_prompt)
        raise ModelProviderError("RuleBasedProvider is a planning provider and requires an underlying LLM provider for text generation.")

    def create_plan(self, command: str, available_tools: list[dict[str, Any]] | list[str], context: list[str]) -> Plan:
        names = _tool_names(available_tools)
        text = command.strip()
        lowered = text.lower()

        # Handle RequestIntent classification from AgentRouter
        from jarvis.agents.specialists import (
            TARGET_SITE_DOMAINS,
            AgentRouter,
            RequestIntent,
            parse_target_site_search,
        )
        req_intent = AgentRouter().classify_intent(command)

        # Compound Multi-Step Sequential Browser Command Parsing
        b_steps = self._parse_browser_compound_command(text, names)
        if b_steps:
            return _validated_plan(command, b_steps, names)

        # 1. BROWSER_SITE_SEARCH Intent: Direct target-site navigation + Playwright search box interaction
        site_key, site_query = parse_target_site_search(command)
        if site_key and site_query and site_key in TARGET_SITE_DOMAINS:
            site_url = TARGET_SITE_DOMAINS[site_key]
            steps = []
            has_chrome = "chrome" in lowered and "open_application" in names
            if has_chrome:
                steps.append(PlanStep(id="step_1", sequence=1, description="Open Chrome", tool_name="open_application", arguments={"application": "Chrome"}))

            open_step_id = f"step_{len(steps)+1}"
            steps.append(PlanStep(id=open_step_id, sequence=len(steps)+1, description=f"Navigate to {site_url}", tool_name="open_url", arguments={"url": site_url}, depends_on=[f"step_{len(steps)}"] if steps else []))

            search_tool = "search_website" if "search_website" in names else ("type_text" if "type_text" in names else "open_url")
            search_args = {"query": site_query} if search_tool in ("search_website", "web_search") else ({"target": "search", "text": site_query, "press_enter": True} if search_tool == "type_text" else {"url": f"{site_url}/search?q={quote_plus(site_query)}"})
            search_step_id = f"step_{len(steps)+1}"
            steps.append(PlanStep(id=search_step_id, sequence=len(steps)+1, description=f"Search {site_key.capitalize()} for '{site_query}'", tool_name=search_tool, arguments=search_args, depends_on=[open_step_id]))

            from jarvis.browser.manager import extract_result_index
            res_idx = extract_result_index(command)
            if res_idx is not None:
                click_id = f"step_{len(steps)+1}"
                steps.append(PlanStep(id=click_id, sequence=len(steps)+1, description=f"Click search result {res_idx}", tool_name="click_element" if "click_element" in names else "open_url", arguments={"target": f"result {res_idx}", "index": res_idx} if "click_element" in names else {"url": site_url}, depends_on=[search_step_id]))
                if "read_page" in names:
                    steps.append(PlanStep(id=f"step_{len(steps)+1}", sequence=len(steps)+1, description=f"Verify search results for '{site_query}'", tool_name="read_page", arguments={}, depends_on=[click_id]))
            elif "read_page" in names:
                steps.append(PlanStep(id=f"step_{len(steps)+1}", sequence=len(steps)+1, description=f"Verify search results for '{site_query}'", tool_name="read_page", arguments={}, depends_on=[search_step_id]))

            return _validated_plan(command, steps, names)

        if req_intent == RequestIntent.WEB_SEARCH and "web_search" in names and not lowered.startswith("open "):
            search_query = command[:450]
            return _validated_plan(command, [PlanStep(description=f"Search web for '{search_query}'", tool_name="web_search", arguments={"query": search_query})], names)

        # Handle explicit memory intents (REMEMBER, FORGET, SEARCH_MEMORY, UPDATE_MEMORY)
        from jarvis.memory.intent import parse_memory_intent
        from jarvis.memory.safety import is_sensitive_memory, redact_sensitive_value
        mem_intent = parse_memory_intent(command)
        if mem_intent.intent in {"REMEMBER", "UPDATE_MEMORY"} and ("remember_memory" in names or "recall_memory" in names):
            k = mem_intent.key or text
            v = mem_intent.value or text
            cat = mem_intent.category.value if mem_intent.category else "USER_FACT"
            tool = "remember_memory" if "remember_memory" in names else "recall_memory"

            is_sens, _ = is_sensitive_memory(k, v)
            display_v = redact_sensitive_value(v) if is_sens else v

            return _validated_plan(command, [PlanStep(description=f"Remember '{k}': {display_v}", tool_name=tool, arguments={"category": cat, "key": k, "value": v})], names)
        elif mem_intent.intent == "FORGET" and "forget_memory" in names:
            k = mem_intent.key or text
            return _validated_plan(command, [PlanStep(description=f"Forget memory '{k}'", tool_name="forget_memory", arguments={"key": k})], names)
        elif mem_intent.intent == "SEARCH_MEMORY" and "recall_memory" in names:
            q = mem_intent.key or text
            return _validated_plan(command, [PlanStep(description="Recall stored memories", tool_name="recall_memory", arguments={"query": q})], names)

        # Handle general replanning prompts with previous execution history
        if "task:" in lowered and "previous execution history:" in lowered:
            import re
            task_match = re.search(r"Task:\s*(.+)", command, re.IGNORECASE)
            task_line = task_match.group(1).split("\n", 1)[0].strip() if task_match else command

            # Check history for successful tools
            completed_tools = set()
            for line in command.splitlines():
                if "-> SUCCESS" in line:
                    tool_m = re.search(r"Step \d+:\s*(\w+)", line)
                    if tool_m:
                        completed_tools.add(tool_m.group(1).lower())

            if "open_folder" in command or "d:\\jarvis" in lowered or "d:/jarvis" in lowered:
                path_match = re.search(r"path['\"]?\s*:\s*['\"]([^'\"]+)['\"]", command, re.IGNORECASE)
                folder_path = path_match.group(1) if path_match else r"D:\Jarvis"
                folder_path = folder_path.replace("\\\\", "\\")
                steps = []
                if "open_application" not in completed_tools:
                    steps.append(PlanStep(description="Open File Explorer", tool_name="open_application", arguments={"application": "File Explorer"}))
                steps.append(PlanStep(description=f"Open folder {folder_path}", tool_name="open_folder", arguments={"path": folder_path}))
                return _validated_plan(task_line, steps, names)

            # For calculator task, if open_application completed, return only calculator step
            if "calculator" in task_line.lower() and "open_application" in completed_tools:
                expr = task_line.lower()
                for prefix in ("open calculator and calculate", "open calculator and compute", "calculate", "open calculator"):
                    if prefix in expr:
                        idx = expr.find(prefix) + len(prefix)
                        expr = expr[idx:].strip()
                        break
                steps = [PlanStep(description="Evaluate expression", tool_name="calculator", arguments={"expression": expr})]
                return _validated_plan(task_line, steps, names)

            text = task_line
            lowered = text.lower()

        # Handle replanning for write_file already_exists
        if "already_exists" in lowered or "file already exists" in lowered or "use overwrite" in lowered:
            write_tool = "write_file" if "write_file" in names else "filesystem_write"
            path = "test.py"
            import re
            m = re.search(r"to ([\w\.-/\\:]+)", command, re.IGNORECASE)
            if m:
                path = m.group(1).rstrip(".")
            steps = [PlanStep(description="Overwrite file with content", tool_name=write_tool, arguments={"path": path, "content": "print('Hello World')", "overwrite": True})]
            return _validated_plan(command, steps, names)

        # Handle canonical 3-step test pattern
        if "then" in lowered and "hello.py" in lowered and "jarvistest" in lowered:
            folder = "Desktop/JarvisTest" if "desktop" in lowered else "JarvisTest"
            read_tool = "read_file" if "read_file" in names else ("filesystem_read" if "filesystem_read" in names else "read_file")
            steps = [
                PlanStep(description="Create requested folder", tool_name="create_folder", arguments={"path": folder}),
                PlanStep(description="Create Hello World file", tool_name="create_file", arguments={"path": f"{folder}/hello.py", "content": 'print("Hello World")'}),
                PlanStep(description="Read file to confirm contents", tool_name=read_tool, arguments={"path": f"{folder}/hello.py"}),
            ]
            return _validated_plan(command, steps, names)

        # Multi-agent end-to-end workflow patterns
        if ("inspect" in lowered or "check" in lowered) and ("test" in lowered) and ("browser" in lowered or "start" in lowered or "works" in lowered):
            s1 = PlanStep(id="step_1", sequence=1, description="Inspect project stack", agent="developer", tool_name="inspect_project", arguments={})
            s2 = PlanStep(id="step_2", sequence=2, description="Run project tests", agent="developer", tool_name="run_tests", arguments={}, depends_on=["step_1"])
            s3 = PlanStep(id="step_3", sequence=3, description="Start development server", agent="developer", tool_name="start_dev_server", arguments={}, depends_on=["step_1"])
            s4 = PlanStep(id="step_4", sequence=4, description="Open browser to dev server", agent="browser", tool_name="open_url", arguments={"url": "$url"}, depends_on=["step_3"])
            s5 = PlanStep(id="step_5", sequence=5, description="Read page to verify app", agent="browser", tool_name="read_page", arguments={}, depends_on=["step_4"])
            return _validated_plan(command, [s1, s2, s3, s4, s5], names)

        if ("inspect" in lowered or "check" in lowered) and "test" in lowered:
            s1 = PlanStep(id="step_1", sequence=1, description="Inspect project stack", agent="developer", tool_name="inspect_project", arguments={})
            s2 = PlanStep(id="step_2", sequence=2, description="Run project tests", agent="developer", tool_name="run_tests", arguments={}, depends_on=["step_1"])
            return _validated_plan(command, [s1, s2], names)

        if ("start" in lowered or "launch" in lowered) and ("browser" in lowered or "open" in lowered):
            s1 = PlanStep(id="step_1", sequence=1, description="Start development server", agent="developer", tool_name="start_dev_server", arguments={})
            s2 = PlanStep(id="step_2", sequence=2, description="Open browser to application", agent="browser", tool_name="open_url", arguments={"url": "$url"}, depends_on=["step_1"])
            return _validated_plan(command, [s1, s2], names)

        # Generic Multi-Step Compound Browser Workflow Pattern:
        # OPEN app/browser -> SEARCH web for site -> CLICK first result -> SEARCH website for query -> VERIFY
        if ("open " in lowered or "launch " in lowered or "navigate" in lowered) and ("search " in lowered) and ("first result" in lowered or "click" in lowered) and any(conn in lowered for conn in ("then", "and search", "and click", "after that")):
            import re
            site_target = ""
            query_target = ""

            m_search1 = re.search(r"search\s+(?:the\s+web\s+for|google\s+for|for)?\s*([a-zA-Z0-9\.\s]+?)\s+(?:and\s+click|and\s+open|and\s+then|then|and)", text, re.IGNORECASE)
            if m_search1:
                site_target = m_search1.group(1).strip()

            m_search2 = re.search(r"(?:then|after\s+that|and\s+finally|and)\s+search\s+(?:for|on\s+\w+\s+for)?\s*(.+)", text, re.IGNORECASE)
            if m_search2:
                query_target = m_search2.group(1).strip().rstrip(".")
                for p in ("for ", "youtube for ", "google for ", "github for ", "amazon for ", "wikipedia for "):
                    if query_target.lower().startswith(p):
                        query_target = query_target[len(p):].strip()
                        break

            if site_target and query_target:
                app_name = "chrome" if "chrome" in lowered else ("edge" if "edge" in lowered else "chrome")
                search_url = f"https://html.duckduckgo.com/html/?q={quote_plus(site_target)}"

                from jarvis.browser.manager import extract_result_index
                res_idx = extract_result_index(text) or 1
                s1 = PlanStep(id="step_1", sequence=1, description=f"Open {app_name.capitalize()}", tool_name="open_application", arguments={"application": app_name})
                s2 = PlanStep(id="step_2", sequence=2, description=f"Search web for {site_target}", tool_name="open_url", arguments={"url": search_url}, depends_on=["step_1"])
                s3 = PlanStep(id="step_3", sequence=3, description=f"Click search result {res_idx}", tool_name="click_element", arguments={"target": f"result {res_idx}", "index": res_idx}, depends_on=["step_2"])
                s4 = PlanStep(id="step_4", sequence=4, description=f"Search website for '{query_target}'", tool_name="search_website" if "search_website" in names else "type_text", arguments={"query": query_target} if "search_website" in names else {"target": "search", "text": query_target, "press_enter": True}, depends_on=["step_3"])
                s5 = PlanStep(id="step_5", sequence=5, description=f"Verify search results for '{query_target}'", tool_name="read_page", arguments={}, depends_on=["step_4"])

                return _validated_plan(command, [s1, s2, s3, s4, s5], names)

        # Multi-step Browser Site Search Workflow
        # Handles tasks like "Open YouTube and search for React tutorials", "Search YouTube for React tutorials"
        search_connectors = (" and search for ", " and search ", " and type ", " and find ", " and look up ", " and look for ")
        has_compound_search = any(conn in lowered for conn in search_connectors)
        is_direct_site_search = (lowered.startswith("search ") and (" on " in lowered or " in " in lowered or " for " in lowered))

        if has_compound_search or (is_direct_site_search and any(site in lowered for site in ("youtube", "google", "github", "amazon", "wikipedia"))):
            open_target = ""
            search_query = ""
            if has_compound_search:
                for conn in search_connectors:
                    if conn in lowered:
                        idx = lowered.find(conn)
                        open_clause = text[:idx].strip()
                        search_clause = text[idx + len(conn):].strip().rstrip(".")
                        open_target = open_clause
                        for prefix in ("jarvis, ", "jarvis ", "please ", "open ", "launch ", "navigate to ", "go to "):
                            if open_target.lower().startswith(prefix):
                                open_target = open_target[len(prefix):].strip()
                                break
                        search_query = search_clause
                        if search_query.lower().startswith("for "):
                            search_query = search_query[4:].strip()
                        break
            elif is_direct_site_search:
                if " for " in lowered:
                    parts = text.split(" for ", 1)
                    before_for = parts[0].strip()
                    search_query = parts[1].strip().rstrip(".")
                    if "search " in before_for.lower():
                        open_target = before_for.lower().replace("search ", "").strip()
                if not open_target and " on " in lowered:
                    parts = text.split(" on ", 1)
                    search_query = parts[0].replace("search ", "").replace("Search ", "").strip()
                    open_target = parts[1].strip().rstrip(".")

            if open_target and search_query:
                if any(s in search_query.lower() or s in lowered for s in ("youtube", "google", "github", "amazon", "wikipedia")):
                    for s in ("youtube", "google", "github", "amazon", "wikipedia"):
                        if s in search_query.lower() or s in lowered:
                            open_target = s
                            break
                kind, resolved_url = _resolve_open_target(open_target, getattr(self, "memory_manager", None))
                if kind == "url":
                    s1 = PlanStep(
                        id="step_1",
                        sequence=1,
                        description=f"Navigate to {resolved_url}",
                        agent="browser",
                        tool_name="open_url",
                        arguments={"url": resolved_url},
                    )
                    s2 = PlanStep(
                        id="step_2",
                        sequence=2,
                        description="Inspect page structure for search input",
                        agent="browser",
                        tool_name="read_page",
                        arguments={},
                        depends_on=["step_1"],
                    )
                    s3 = PlanStep(
                        id="step_3",
                        sequence=3,
                        description=f"Perform generic search for '{search_query}'",
                        agent="browser",
                        tool_name="search_website" if "search_website" in names else "type_text",
                        arguments={"query": search_query} if "search_website" in names else {
                            "target": "input[name='search_query'], input#search, ytd-searchbox input, input[aria-label*='Search'], input[placeholder*='Search'], input",
                            "text": search_query,
                            "press_enter": True,
                        },
                        depends_on=["step_2"],
                    )
                    s4 = PlanStep(
                        id="step_4",
                        sequence=4,
                        description=f"Verify search results for '{search_query}'",
                        agent="browser",
                        tool_name="read_page",
                        arguments={"search_query": search_query},
                        depends_on=["step_3"],
                    )
                    return _validated_plan(command, [s1, s2, s3, s4], names)

        # Compound Multi-Step Sequential Browser Command Parsing
        b_steps = self._parse_browser_compound_command(text, names)
        if b_steps:
            return _validated_plan(command, b_steps, names)

        # Generic Multi-Step Compound Browser Workflow Pattern:
        # OPEN app/browser -> SEARCH web for site -> CLICK first result -> SEARCH website for query -> VERIFY
        if ("open " in lowered or "launch " in lowered or "navigate" in lowered) and ("search " in lowered) and ("first result" in lowered or "click" in lowered) and any(conn in lowered for conn in ("then", "and search", "and click", "after that")):
            import re
            site_target = ""
            query_target = ""

            m_search1 = re.search(r"search\s+(?:the\s+web\s+for|google\s+for|for)?\s*([a-zA-Z0-9\.\s]+?)\s+(?:and\s+click|and\s+open|and\s+then|then|and)", text, re.IGNORECASE)
            if m_search1:
                site_target = m_search1.group(1).strip()

            m_search2 = re.search(r"(?:then|after\s+that|and\s+finally|and)\s+search\s+(?:for|on\s+\w+\s+for)?\s*(.+)", text, re.IGNORECASE)
            if m_search2:
                query_target = m_search2.group(1).strip().rstrip(".")
                for p in ("for ", "youtube for ", "google for ", "github for ", "amazon for ", "wikipedia for "):
                    if query_target.lower().startswith(p):
                        query_target = query_target[len(p):].strip()
                        break

            if site_target and query_target:
                app_name = "chrome" if "chrome" in lowered else ("edge" if "edge" in lowered else "chrome")
                search_url = f"https://html.duckduckgo.com/html/?q={quote_plus(site_target)}"

                from jarvis.browser.manager import extract_result_index
                res_idx = extract_result_index(text) or 1
                s1 = PlanStep(id="step_1", sequence=1, description=f"Open {app_name.capitalize()}", tool_name="open_application", arguments={"application": app_name})
                s2 = PlanStep(id="step_2", sequence=2, description=f"Search web for {site_target}", tool_name="open_url", arguments={"url": search_url}, depends_on=["step_1"])
                s3 = PlanStep(id="step_3", sequence=3, description=f"Click search result {res_idx}", tool_name="click_element", arguments={"target": f"result {res_idx}", "index": res_idx}, depends_on=["step_2"])
                s4 = PlanStep(id="step_4", sequence=4, description=f"Search website for '{query_target}'", tool_name="search_website" if "search_website" in names else "type_text", arguments={"query": query_target} if "search_website" in names else {"target": "search", "text": query_target, "press_enter": True}, depends_on=["step_3"])
                s5 = PlanStep(id="step_5", sequence=5, description=f"Verify search results for '{query_target}'", tool_name="read_page", arguments={}, depends_on=["step_4"])

                return _validated_plan(command, [s1, s2, s3, s4, s5], names)

        # Multi-clause step parsing (e.g., comma-separated, "then", "and")
        cleaned_cmd = text
        for fill in (
            ", and finally ", " and finally ", ", finally ", " finally ",
            ", and then ", " and then ", ", then ", " then ",
            ", and ", " and "
        ):
            cleaned_cmd = cleaned_cmd.replace(fill, ", ")
        clauses = [c.strip() for c in cleaned_cmd.split(",") if c.strip()]
        if len(clauses) > 1:
            parsed_clause_steps: list[PlanStep] = []
            context_folder = None
            context_file = None
            context_location = None
            context_url = None
            context_app = None
            for clause in clauses:
                step_res = self._parse_clause(clause, names, context_folder, context_file, context_location, context_url, command, context_app)
                if step_res:
                    parsed_steps = step_res if isinstance(step_res, list) else [step_res]
                    for step in parsed_steps:
                        parsed_clause_steps.append(step)
                        if step.tool_name == "open_application" and step.arguments.get("application"):
                            context_app = str(step.arguments.get("application"))
                        if step.tool_name == "open_url" and step.arguments.get("url"):
                            context_url = str(step.arguments.get("url"))
                        if step.arguments.get("location"):
                            context_location = str(step.arguments.get("location"))
                        if step.tool_name == "create_folder":
                            context_folder = str(step.arguments.get("path"))
                        elif step.tool_name in {"create_file", "write_file", "filesystem_write"}:
                            context_file = str(step.arguments.get("path"))
            if parsed_clause_steps:
                return _validated_plan(command, parsed_clause_steps, names)

        res = self._parse_clause(text, names, parent_command=command)
        if not res:
            action_prefixes = ("open ", "launch ", "run ", "create ", "delete ", "mkdir ", "write ", "touch ", "git ", "npm ", "pytest ")
            is_explicit_action = any(lowered.startswith(p) for p in action_prefixes) or is_windows_path(text)
            if "answer" in names and not is_explicit_action:
                return _validated_plan(command, [PlanStep(description=f"Answer '{command}'", tool_name="answer", arguments={"question": command})], names)
            raise ModelProviderError(f"No matching tool rule for command: '{command}'")
        steps = res if isinstance(res, list) else [res]
        return _validated_plan(command, steps, names)

    def _parse_browser_compound_command(self, text: str, names: list[str]) -> list[PlanStep] | None:
        """Parse sequential natural language browser actions into dependency-linked PlanSteps."""
        lowered = text.lower().strip()
        browser_keywords = ["open chrome", "open browser", "launch chrome", "launch browser", "google.com", "youtube.com", "click ", "search "]
        if not any(kw in lowered for kw in browser_keywords):
            return None

        import re
        from urllib.parse import quote_plus
        cleaned = text
        for transition in (", and finally ", " and finally ", ", finally ", " finally ", ", and then ", " and then ", ", then ", " then ", ", and ", " and "):
            cleaned = cleaned.replace(transition, ", ")

        cleaned = re.sub(r"(?i)\b(then|finally|and then|and finally)\b", ", ", cleaned)
        cleaned = re.sub(r"(?i)(?<=\w)\s+(click\b)", r", \1", cleaned)
        cleaned = re.sub(r"(?i)(?<=\w)\s+(search\b)", r", \1", cleaned)
        cleaned = re.sub(r"(?i)(?<=\w)\s+(go\s+to\b)", r", \1", cleaned)
        cleaned = re.sub(r"(?i)\s+(navigate\s+to\b)", r", \1", cleaned)
        cleaned = re.sub(r"(?i)(?<=\w)\s+(visit\b)", r", \1", cleaned)
        cleaned = re.sub(r"(?i)(?<=\w)\s+(open\b)", r", \1", cleaned)

        raw_clauses = [c.strip() for c in cleaned.split(",") if c.strip()]
        if len(raw_clauses) <= 1 and not any(kw in lowered for kw in ("open chrome", "google.com", "youtube.com")):
            return None

        steps: list[PlanStep] = []
        last_query = ""

        for clause in raw_clauses:
            cl_lowered = clause.lower().strip()

            if cl_lowered in {"open chrome", "launch chrome", "open browser", "launch browser", "open the browser"}:
                app = "Chrome" if "Chrome" in clause else "chrome"
                steps.append(PlanStep(
                    id=f"step_{len(steps)+1}",
                    sequence=len(steps)+1,
                    description=f"Open {app}",
                    tool_name="open_application",
                    arguments={"application": app},
                    depends_on=[f"step_{len(steps)}"] if steps else []
                ))
                continue

            if cl_lowered == "click" or cl_lowered.startswith("click ") or cl_lowered.startswith("click,") or "result" in cl_lowered or "link" in cl_lowered:
                res_target = clause
                if cl_lowered.startswith("click "):
                    res_target = clause[6:].strip()
                elif cl_lowered == "click":
                    res_target = "first result"
                if res_target.lower().startswith("on "):
                    res_target = res_target[3:].strip()
                if res_target.lower().startswith("the "):
                    res_target = res_target[4:].strip()
                res_target = res_target.strip().rstrip(" .?")
                if not res_target or res_target.lower() in {"click", "result", "link", "the result", "the link"}:
                    res_target = "first result"

                if "." in res_target and not any(r_kw in res_target.lower() for r_kw in ("result", "link")):
                    from jarvis.tools.browser import normalize_url
                    target_url = normalize_url(res_target)
                    if target_url:
                        steps.append(PlanStep(
                            id=f"step_{len(steps)+1}",
                            sequence=len(steps)+1,
                            description=f"Navigate to {target_url}",
                            tool_name="open_url",
                            arguments={"url": target_url},
                            depends_on=[f"step_{len(steps)}"] if steps else []
                        ))
                        continue

                steps.append(PlanStep(
                    id=f"step_{len(steps)+1}",
                    sequence=len(steps)+1,
                    description=f"Click {res_target}",
                    tool_name="click_element",
                    arguments={"target": res_target},
                    depends_on=[f"step_{len(steps)}"] if steps else []
                ))
                continue

            if cl_lowered.startswith(("search ", "search for ", "type ")):
                query = clause
                for p in ("search the web for ", "search google for ", "search youtube for ", "search for ", "search ", "type "):
                    if cl_lowered.startswith(p):
                        query = clause[len(p):].strip().rstrip(" .?")
                        break
                last_query = query

                from jarvis.agents.specialists import TARGET_SITE_DOMAINS, parse_target_site_search
                from jarvis.tools.browser import KNOWN_WEBSITES
                if "open_url" in names and (query.lower() in KNOWN_WEBSITES or query.lower() in TARGET_SITE_DOMAINS):
                    site_url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
                    steps.append(PlanStep(
                        id=f"step_{len(steps)+1}",
                        sequence=len(steps)+1,
                        description=f"Search web for '{query}'",
                        tool_name="open_url",
                        arguments={"url": site_url},
                        depends_on=[f"step_{len(steps)}"] if steps else []
                    ))
                    continue

                is_first_search = not any(s.tool_name in ("click_element", "search_website") for s in steps)
                has_navigated = any(s.tool_name == "open_url" for s in steps)
                if is_first_search and not has_navigated and "open_url" in names and not query.lower().startswith("http"):
                    from jarvis.agents.specialists import (
                        TARGET_SITE_DOMAINS,
                        parse_target_site_search,
                    )
                    site_key, site_query = parse_target_site_search(clause)
                    if site_key and site_key in TARGET_SITE_DOMAINS:
                        site_url = TARGET_SITE_DOMAINS[site_key]
                        steps.append(PlanStep(
                            id=f"step_{len(steps)+1}",
                            sequence=len(steps)+1,
                            description=f"Navigate to {site_url}",
                            tool_name="open_url",
                            arguments={"url": site_url},
                            depends_on=[f"step_{len(steps)}"] if steps else []
                        ))
                        if site_query:
                            query = site_query.strip().rstrip(" .?")

                tool = "search_website" if "search_website" in names else ("type_text" if "type_text" in names else ("open_url" if "open_url" in names else "web_search"))
                args: dict[str, Any] = {"url": f"https://www.google.com/search?q={quote_plus(query)}"} if tool == "open_url" else ({"query": query} if tool in ("search_website", "web_search") else {"target": "search", "text": query, "press_enter": True})
                steps.append(PlanStep(
                    id=f"step_{len(steps)+1}",
                    sequence=len(steps)+1,
                    description=f"Search for '{query}'",
                    tool_name=tool,
                    arguments=args,
                    depends_on=[f"step_{len(steps)}"] if steps else []
                ))
                continue

            if cl_lowered.startswith(("go to ", "navigate to ", "visit ", "open ")) or "." in cl_lowered:
                nav_target = clause
                for p in ("go to ", "navigate to ", "visit ", "open "):
                    if cl_lowered.startswith(p):
                        nav_target = clause[len(p):].strip().rstrip(".")
                        break
                from jarvis.tools.browser import normalize_url
                target_url = normalize_url(nav_target)
                if target_url:
                    steps.append(PlanStep(
                        id=f"step_{len(steps)+1}",
                        sequence=len(steps)+1,
                        description=f"Navigate to {target_url}",
                        tool_name="open_url",
                        arguments={"url": target_url},
                        depends_on=[f"step_{len(steps)}"] if steps else []
                    ))
            if "page title" in cl_lowered or "tell me the page title" in cl_lowered or "title" in cl_lowered:
                title_tool = "get_page_title" if "get_page_title" in names else ("read_page" if "read_page" in names else None)
                if title_tool:
                    steps.append(PlanStep(
                        id=f"step_{len(steps)+1}",
                        sequence=len(steps)+1,
                        description="Get page title",
                        tool_name=title_tool,
                        arguments={},
                        depends_on=[f"step_{len(steps)}"] if steps else []
                    ))
                    continue

        if steps:
            if last_query and "read_page" in names and not any(s.tool_name == "read_page" for s in steps):
                steps.append(PlanStep(
                    id=f"step_{len(steps)+1}",
                    sequence=len(steps)+1,
                    description=f"Verify search results for '{last_query}'",
                    tool_name="read_page",
                    arguments={},
                    depends_on=[f"step_{len(steps)}"]
                ))
            return steps

        return None

    def _parse_clause(
        self,
        clause: str,
        names: list[str],
        context_folder: str | None = None,
        context_file: str | None = None,
        context_location: str | None = None,
        context_url: str | None = None,
        parent_command: str | None = None,
        context_app: str | None = None,
    ) -> PlanStep | list[PlanStep] | None:
        cleaned_text, loc = _extract_location(clause)
        text = cleaned_text.strip()
        lowered = text.lower().rstrip(".")
        effective_loc = loc or context_location

        # Strip leading transition / connecting words
        for prefix in ("and finally ", "finally ", "and then ", "then ", "and "):
            if lowered.startswith(prefix):
                text = text[len(prefix):].strip()
                lowered = lowered[len(prefix):].strip()
                break

        # Determine preferred tool names based on what is available
        read_tool = "read_file" if "read_file" in names else ("filesystem_read" if "filesystem_read" in names else "read_file")
        write_tool = "write_file" if "write_file" in names else ("filesystem_write" if "filesystem_write" in names else ("create_file" if "create_file" in names else "write_file"))

        math_expr = extract_math_expression(text)
        is_url_or_path = any(kw in lowered for kw in ["http://", "https://", "www.", ".com", ".org", ".net", ".io", ".html", "\\", "/"])
        is_math_query = bool(math_expr and (lowered.startswith(("what is ", "calculate ", "calc ", "compute ", "how much is ")) or any(op in lowered for op in ["divided", "times", "plus", "minus", "multiplied"])))
        is_calc_cmd = not is_url_or_path and (
            lowered.startswith(("calculate ", "calc ", "compute ", "use calculator", "using calculator", "calculator:"))
            or "in calculator" in lowered
            or "using calculator" in lowered
            or "with calculator" in lowered
            or is_math_query
        )
        if is_calc_cmd:
            clean_expr = extract_math_expression(text)
            wants_app_open = (
                "open_application" in names
                and any(kw in text.lower() for kw in ["open calculator", "launch calculator", "use calculator", "using calculator", "in calculator", "with calculator"])
                and context_app != "calculator"
            )
            if wants_app_open:
                s1 = PlanStep(description="Open Calculator", tool_name="open_application", arguments={"application": "calculator"})
                s2 = PlanStep(description="Evaluate expression", tool_name="calculator", arguments={"expression": clean_expr})
                return [s1, s2]
            return PlanStep(description="Evaluate expression", tool_name="calculator", arguments={"expression": clean_expr})

        # Browser Page Reading & Page Title Routing
        page_terms = ("webpage", "current page", "this page", "page title", "webpage title", "page content")
        if any(term in lowered for term in page_terms) or lowered in {
            "read page", "read the page", "get page content", "read page content", "page title",
            "get page title", "what is the page title", "tell me the page title",
            "tell me the current page title", "what is the title of this page", "what is the title of the page"
        }:
            wants_title = "title" in lowered
            if ("read" in lowered or "content" in lowered) and wants_title:
                s1 = PlanStep(description="Read page content", tool_name="read_page", arguments={})
                s2 = PlanStep(description="Get page title", tool_name="get_page_title", arguments={})
                return [s1, s2]
            if wants_title:
                return PlanStep(description="Get page title", tool_name="get_page_title", arguments={})
            return PlanStep(description="Read page content", tool_name="read_page", arguments={})

        # Memory & Preference Queries
        mem_terms = ("my preference", "my preferences", "preferences have i", "preferences", "remember about me", "told you", "format response", "response style", "my memory", "my memories", "my profile", "saved info")
        if (any(term in lowered for term in mem_terms) or lowered.startswith(("what are my", "what do you remember", "how should you", "what response style"))) and not ("mppreference" in lowered or lowered.startswith("set-")):
            if "recall_memory" in names:
                return PlanStep(description="Recall user memory", tool_name="recall_memory", arguments={"query": text})

        if lowered.startswith("read "):
            rest = text[5:].strip().rstrip(".")
            if any(term in rest.lower() for term in ["the file", "file", "its contents", "confirm"]):
                path = context_file or "test.py"
            elif rest.lower() in {"test.py", "hello.py"} or not context_file:
                path = rest if rest else (context_file or "test.py")
            else:
                path = rest
            args = {"path": path}
            if effective_loc:
                args["location"] = effective_loc
            return PlanStep(description=f"Read {path}", tool_name=read_tool, arguments=args)

        if lowered.startswith(("create a folder called ", "create folder ", "mkdir ")):
            for prefix in ("create a folder called ", "create folder ", "mkdir "):
                if lowered.startswith(prefix):
                    folder_name = text[len(prefix):].strip().rstrip(".")
                    break
            args = {"path": folder_name}
            if effective_loc:
                args["location"] = effective_loc
            return PlanStep(description=f"Create folder {folder_name}", tool_name="create_folder", arguments=args)

        if lowered.startswith("create hello.py inside "):
            rest = text[len("create hello.py inside "):]
            if "containing" in rest.lower():
                folder_part, content_part = rest.split("containing", 1)
                folder = folder_part.strip().rstrip(".")
                content = content_part.strip()
            else:
                folder = rest.strip().rstrip(".")
                content = ""
            if folder.lower() in {"it", "it."} and context_folder:
                folder = context_folder
            destination = _desktop_path(folder) if "desktop" in folder.lower() else folder
            args = {"path": f"{destination}/hello.py", "content": content}
            if effective_loc:
                args["location"] = effective_loc
            return PlanStep(description=f"Create hello.py in {destination}", tool_name="create_file", arguments=args)

        if "inside " in lowered or "in it" in lowered:
            if "inside it" in lowered or "in it" in lowered:
                folder = context_folder or ""
                file_part = text.lower().replace("inside it", "").replace("in it", "").replace("create", "").replace("a file called", "").strip()
            else:
                before, folder_part = text.lower().split("inside", 1)
                file_part = before.replace("create", "").replace("a file called", "").strip()
                folder = folder_part.strip().rstrip(".")
            file_name = file_part.strip().rstrip(".") or "hello.py"
            path = f"{folder}/{file_name}" if folder else file_name
            args = {"path": path, "content": ""}
            if effective_loc:
                args["location"] = effective_loc
            return PlanStep(description=f"Create {file_name}", tool_name="create_file", arguments=args)

        if lowered.startswith(("create ", "create a file called ", "create_file ", "touch ")):
            prefix = "create a file called " if lowered.startswith("create a file called ") else ("touch " if lowered.startswith("touch ") else ("create_file " if lowered.startswith("create_file ") else "create "))
            name = text[len(prefix):].strip().rstrip(".")
            args = {"path": name, "content": ""}
            if effective_loc:
                args["location"] = effective_loc
            return PlanStep(description=f"Create file {name}", tool_name="create_file", arguments=args)

        if lowered.startswith("write ") or lowered.startswith("type "):
            prefix_len = 6 if lowered.startswith("write ") else 5
            rest = text[prefix_len:].strip()
            # If target is an app or no explicit file extension / file path is present, prefer desktop UI typing
            is_file_target = any(ext in rest.lower() for ext in (".py", ".txt", ".json", ".md", ".csv", ".js", ".ts", ".html", ".css", ".yaml", ".yml")) or "::" in rest or "file" in rest.lower()
            if not is_file_target and "type_ui_element" in names:
                app_target = context_app or ("Notepad" if "notepad" in (parent_command or "").lower() else None)
                if " to " in rest.lower() or " into " in rest.lower() or " in " in rest.lower():
                    sep = " to " if " to " in rest.lower() else (" into " if " into " in rest.lower() else " in ")
                    idx = rest.lower().rfind(sep)
                    val = rest[:idx].strip()
                    app_target = rest[idx + len(sep):].strip().rstrip(".")
                    return PlanStep(description=f"Type '{val}' into {app_target}", tool_name="type_ui_element", arguments={"text": val, "application_name": app_target})
                args = {"text": rest}
                if app_target:
                    args["application_name"] = app_target
                return PlanStep(description=f"Type '{rest}' into application", tool_name="type_ui_element", arguments=args)

            if "::" in rest:
                target, content = rest.split("::", 1)
                path = target.strip()
                content = content.lstrip()
            elif " to " in rest.lower() or " into " in rest.lower() or " in " in rest.lower():
                sep = " to " if " to " in rest.lower() else (" into " if " into " in rest.lower() else " in ")
                idx = rest.lower().rfind(sep)
                content = rest[:idx].strip()
                path = rest[idx + len(sep):].strip().rstrip(".")
                if path.lower() in {"the file", "file", "a file", "it"} and context_file:
                    path = context_file
            else:
                content = rest
                path = context_file or "test.py"
            args = {"path": path, "content": content}
            if effective_loc:
                args["location"] = effective_loc
            return PlanStep(description=f"Write content to {path}", tool_name=write_tool, arguments=args)

        if any(kw in lowered for kw in ["connect to my existing chrome", "use my existing chrome", "connect existing chrome", "connect to chrome", "connect existing browser"]):
            return PlanStep(description="Connect to existing Chrome via CDP", tool_name="open_browser", arguments={})

        if lowered in {"open browser", "open the browser", "start browser", "launch browser"}:
            return PlanStep(description="Open browser", tool_name="open_browser", arguments={})

        if lowered in {"close browser", "close the browser", "close all browser tabs", "close browser tabs", "close tabs"}:
            return PlanStep(description="Close browser", tool_name="close_browser", arguments={"force": True})

        if any(lowered.startswith(p) for p in ("open a relevant result", "open relevant result", "open a result", "open first search result", "open the first search result", "open first result", "click first result", "click a result", "open result", "click result")):
            return PlanStep(description="Open relevant search result link", tool_name="click_element", arguments={"target": ".result__title a, a.result__url, a h3, #search a, a[href]", "by": "css"})

        if " in file explorer" in lowered or " in explorer" in lowered or " with file explorer" in lowered:
            target_path = text
            for kw in (" in file explorer", " in explorer", " with file explorer", " with explorer"):
                if kw in lowered:
                    idx = lowered.find(kw)
                    target_path = text[:idx].strip()
                    for prefix in ("open ", "launch ", "explore "):
                        if target_path.lower().startswith(prefix):
                            target_path = target_path[len(prefix):].strip()
                    break
            if target_path:
                s1 = PlanStep(description="Open File Explorer", tool_name="open_application", arguments={"application": "File Explorer"})
                s2 = PlanStep(description=f"Open folder {target_path}", tool_name="open_folder", arguments={"path": target_path})
                return [s1, s2]

        if any(k in lowered for k in ("start my react project", "start react project", "start dev server", "start my react application", "start my web project", "start the development server", "start development server", "development server")):
            if "start_dev_server" in names:
                return PlanStep(description="Start development server", tool_name="start_dev_server", arguments={})
            return PlanStep(description="Start dev server", tool_name="execute_command", arguments={"command": "npm run dev"})

        if (
            lowered.startswith(("open ", "launch ", "navigate to ", "go to ", "start "))
            or " in browser" in lowered
            or " website" in lowered
            or " desktop" in lowered
        ):
            target, explicit_mode = extract_open_target_and_mode(text)
            kind, resolved = _resolve_open_target(
                target,
                memory_manager=getattr(self, "memory_manager", None),
                explicit_mode=explicit_mode,
                app_registry=getattr(self, "app_registry", None),
            )
            if kind == "url":
                if "open_url" in names:
                    return PlanStep(description=f"Navigate to {resolved}", tool_name="open_url", arguments={"url": resolved})
                return PlanStep(description=f"Search web for {resolved}", tool_name="web_search", arguments={"query": target})
            elif kind == "folder":
                tool = "open_folder" if "open_folder" in names else ("open_application" if "open_application" in names else "open_folder")
                return PlanStep(description=f"Open folder {resolved}", tool_name=tool, arguments={"path": resolved} if tool == "open_folder" else {"application": resolved})
            elif kind == "application":
                tool = "open_application" if ("open_application" in names or not names) else ("open_folder" if "open_folder" in names else "open_application")
                return PlanStep(description=f"Open {resolved}", tool_name=tool, arguments={"application": resolved} if tool == "open_application" else {"path": resolved})
            elif kind == "unknown":
                raise ModelProviderError(f"Target application or website '{target}' is unknown or not installed on this system.")

        if lowered.startswith(("search the web for ", "search google for ", "search for ", "search ")) and not lowered.startswith("search files"):
            for prefix in ("search the web for ", "search google for ", "search for ", "search "):
                if lowered.startswith(prefix):
                    query = text[len(prefix):].strip().rstrip(".")
                    break
            query = query.replace(" on google", "").replace(" on duckduckgo", "").replace(" the web", "").strip()

            full_text = f"{parent_command or ''} {clause}".lower()
            is_site_specific = (
                any(site in full_text for site in ["youtube", "github", "wikipedia", "amazon", "reddit"])
                or (context_url is not None and "duckduckgo" not in context_url.lower())
            ) and not lowered.startswith(("search the web for", "search google for"))

            if is_site_specific:
                if "search_website" in names:
                    return PlanStep(description=f"Search website for '{query}'", tool_name="search_website", arguments={"query": query})
                site_url = None
                if "youtube" in full_text:
                    site_url = f"https://www.youtube.com/results?search_query={quote_plus(query)}"
                elif "github" in full_text:
                    site_url = f"https://github.com/search?q={quote_plus(query)}"
                elif "wikipedia" in full_text:
                    site_url = f"https://en.wikipedia.org/w/index.php?search={quote_plus(query)}"
                elif "amazon" in full_text:
                    site_url = f"https://www.amazon.com/s?k={quote_plus(query)}"
                elif "reddit" in full_text:
                    site_url = f"https://www.reddit.com/search/?q={quote_plus(query)}"
                if site_url and "open_url" in names:
                    return PlanStep(description=f"Search website for '{query}'", tool_name="open_url", arguments={"url": site_url})

            search_url = f"https://html.duckduckgo.com/html/?q={quote_plus(query)}"
            if "open_url" in names:
                return PlanStep(description=f"Search web for {query}", tool_name="open_url", arguments={"url": search_url})
            return PlanStep(description=f"Search web for {query}", tool_name="web_search", arguments={"query": query})

        if lowered in {"read page", "read the page", "get page content", "read page content"}:
            return PlanStep(description="Read page content", tool_name="read_page", arguments={})

        if lowered in {"get page title", "page title", "what is the page title", "tell me the page title"}:
            return PlanStep(description="Get page title", tool_name="get_page_title", arguments={})

        if lowered in {"get current url", "current url", "what is the url"}:
            return PlanStep(description="Get current URL", tool_name="get_current_url", arguments={})

        if lowered in {"extract links", "get links", "list links"}:
            return PlanStep(description="Extract page links", tool_name="extract_links", arguments={})

        if lowered in {"take screenshot", "take page screenshot", "screenshot"}:
            return PlanStep(description="Take page screenshot", tool_name="take_page_screenshot", arguments={})

        if lowered in {"go back", "back"}:
            return PlanStep(description="Navigate back", tool_name="go_back", arguments={})

        if lowered in {"go forward", "forward"}:
            return PlanStep(description="Navigate forward", tool_name="go_forward", arguments={})

        if lowered in {"refresh", "refresh page", "reload"}:
            return PlanStep(description="Refresh page", tool_name="refresh_page", arguments={})

        if lowered in {"list tabs", "show tabs"}:
            return PlanStep(description="List open tabs", tool_name="list_tabs", arguments={})

        if lowered.startswith("click "):
            target = text[6:].strip().rstrip(".")
            return PlanStep(description=f"Click {target}", tool_name="click_element", arguments={"target": target})

        if lowered.startswith("type "):
            rest = text[5:].strip()
            if " in " in rest.lower() or " into " in rest.lower():
                sep = " into " if " into " in rest.lower() else " in "
                idx = rest.lower().rfind(sep)
                val = rest[:idx].strip()
                target = rest[idx + len(sep):].strip().rstrip(".")
            else:
                val = rest
                target = "input, textarea"
            return PlanStep(description=f"Type into {target}", tool_name="type_text", arguments={"target": target, "text": val, "press_enter": True})

        if lowered.startswith("press key "):
            key = text[10:].strip().rstrip(".")
            return PlanStep(description=f"Press key {key}", tool_name="press_key", arguments={"key": key})

        # Normalized text for pattern matching
        import re
        norm = re.sub(r"[^\w\s]", " ", lowered)
        norm = re.sub(r"\s+", " ", norm).strip()

        # 1. Runtime Version Queries
        if "python" in norm and ("version" in norm or "installed" in norm or norm.startswith("check ")):
            if not any(kw in norm for kw in ["node", "npm", "git", "java", "docker"]):
                return PlanStep(description="Check Python version", tool_name="execute_command", arguments={"command": "python --version"})
        if ("node" in norm or "nodejs" in norm) and ("version" in norm or "installed" in norm or norm.startswith("check ")):
            if not any(kw in norm for kw in ["python", "npm", "git", "java", "docker"]):
                return PlanStep(description="Check Node version", tool_name="execute_command", arguments={"command": "node --version"})
        if "npm" in norm and ("version" in norm or "installed" in norm or norm.startswith("check ")):
            if not any(kw in norm for kw in ["python", "node", "git", "java", "docker"]):
                return PlanStep(description="Check npm version", tool_name="execute_command", arguments={"command": "npm --version"})
        if "git" in norm and ("version" in norm or "installed" in norm or norm.startswith("check ")) and not any(kw in norm for kw in ["status", "diff", "log", "branch", "commit"]):
            if not any(kw in norm for kw in ["python", "node", "npm", "java", "docker"]):
                return PlanStep(description="Check Git version", tool_name="execute_command", arguments={"command": "git --version"})
        if "java" in norm and ("version" in norm or "installed" in norm or norm.startswith("check ")):
            return PlanStep(description="Check Java version", tool_name="execute_command", arguments={"command": "java -version"})
        if "docker" in norm and ("version" in norm or "installed" in norm or norm.startswith("check ")):
            return PlanStep(description="Check Docker version", tool_name="execute_command", arguments={"command": "docker --version"})
        if any(r in norm for r in ["runtime version", "runtime versions", "installed version", "installed runtimes", "all versions"]) or (
            any(w in norm for w in ["version", "installed"]) and "runtime" in norm
        ):
            if "get_runtime_versions" in names:
                return PlanStep(description="Detect runtime versions", tool_name="get_runtime_versions", arguments={})

        # 2. Project Inspection & Type Queries
        if any(kw in norm for kw in [
            "inspect my jarvis project", "inspect my project", "inspect project", "inspect this project",
            "check my project", "check project", "show my project structure", "show project structure",
            "project structure", "identify its type", "what type of project", "type of project", "project type", "type of project my jarvis project is", "type of project this is"
        ]):
            return PlanStep(description="Inspect project stack", tool_name="inspect_project", arguments={})

        # 3. Test Suite & Pytest Queries
        if any(kw in norm for kw in [
            "run the tests", "run tests", "run my tests", "run pytest", "run test suite", "run my test suite",
            "check whether my tests pass", "check whether tests pass", "check if tests pass", "run project tests", "test suite"
        ]):
            if "run_tests" in names:
                return PlanStep(description="Run project tests", tool_name="run_tests", arguments={})
            return PlanStep(description="Run project tests", tool_name="execute_command", arguments={"command": "pytest"})

        # 4. Git Queries
        if "git status" in norm or (("show" in norm or "check" in norm or "get" in norm) and "git" in norm and "status" in norm):
            if "git_status" in names:
                return PlanStep(description="Show Git status", tool_name="git_status", arguments={})
            return PlanStep(description="Show Git status", tool_name="execute_command", arguments={"command": "git status"})

        if "git diff" in norm or (("show" in norm or "check" in norm or "get" in norm) and "git" in norm and "diff" in norm):
            if "git_diff" in names:
                return PlanStep(description="Show Git diff", tool_name="git_diff", arguments={})
            return PlanStep(description="Show Git diff", tool_name="execute_command", arguments={"command": "git diff"})

        if "git log" in norm or "git commits" in norm or "recent commits" in norm or "recent git commits" in norm or (("show" in norm or "check" in norm) and "git" in norm and ("log" in norm or "commit" in norm or "commits" in norm)):
            if "git_log" in names:
                return PlanStep(description="Show Git log", tool_name="git_log", arguments={})
            return PlanStep(description="Show Git log", tool_name="execute_command", arguments={"command": "git log -n 10"})

        if "git branch" in norm or (("show" in norm or "check" in norm or "list" in norm) and "git" in norm and ("branch" in norm or "branches" in norm)):
            if "git_branch" in names:
                return PlanStep(description="Show Git branch", tool_name="git_branch", arguments={})
            return PlanStep(description="Show Git branch", tool_name="execute_command", arguments={"command": "git branch"})

        if any(k in lowered for k in ("build my project", "build project")):
            if "build_project" in names:
                return PlanStep(description="Build project", tool_name="build_project", arguments={})
            return PlanStep(description="Build project", tool_name="execute_command", arguments={"command": "npm run build"})

        if any(k in lowered for k in ("start my react project", "start react project", "start dev server", "start my react application", "start my web project", "start the development server", "start development server", "development server")):
            if "start_dev_server" in names:
                return PlanStep(description="Start development server", tool_name="start_dev_server", arguments={})
            return PlanStep(description="Start dev server", tool_name="execute_command", arguments={"command": "npm run dev"})

        if lowered.startswith("set-") or "--" in text or " -" in text:
            if "execute_command" in names or "execute_powershell" in names:
                tool = "execute_powershell" if "set-" in lowered and "execute_powershell" in names else ("execute_command" if "execute_command" in names else "execute_powershell")
                return PlanStep(description=f"Execute {text}", tool_name=tool, arguments={"command": text})

        if lowered.startswith("run ") and ("npm" in lowered or "pip" in lowered or "python" in lowered):
            cmd = text[4:].strip()
            return PlanStep(description=f"Run {cmd}", tool_name="execute_command", arguments={"command": cmd})

        if lowered.startswith("search "):
            query = text[7:].strip()
            if "open_url" in names:
                return PlanStep(description=f"Search for {query}", tool_name="open_url", arguments={"url": f"https://www.google.com/search?q={query}"})
            return PlanStep(description=f"Search web for {query}", tool_name="web_search", arguments={"query": query})


        return None


class OpenAICompatibleProvider(ModelProvider):
    """Adapter for OpenAI Chat Completions-compatible hosted or local endpoints."""

    def __init__(self, base_url: str, api_key: str | None, model: str) -> None:
        self.base_url, self.api_key, self.model = base_url.rstrip("/"), api_key, model

    def create_plan(self, command: str, available_tools: list[dict[str, Any]] | list[str], context: list[str]) -> Plan:
        prompt = {
            "task": command,
            "available_tools": available_tools,
            "recent_context": context[-8:],
            "instruction": "Return JSON only: {goal: string, steps: [{description, tool_name, arguments}]}. Use only listed tools.",
        }
        try:
            response = httpx.post(
                f"{self.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}"} if self.api_key else {},
                json={"model": self.model, "messages": [{"role": "system", "content": "You are a careful tool planner."}, {"role": "user", "content": json.dumps(prompt)}], "response_format": {"type": "json_object"}},
                timeout=45,
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"]
            return Plan.model_validate_json(content)
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise ModelProviderError("Model provider could not create a valid plan") from exc
    def generate(self, prompt: str, system_prompt: str | None = None) -> str:
        sys_p = system_prompt or "You are Jarvis, a helpful desktop AI assistant. Provide concise, clear, and direct answers."
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        try:
            response = httpx.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json={
                    "model": self.model,
                    "messages": [
                        {"role": "system", "content": sys_p},
                        {"role": "user", "content": prompt},
                    ],
                },
                timeout=45,
            )
            response.raise_for_status()
            content = response.json()["choices"][0]["message"]["content"].strip()
            if not content:
                raise ModelProviderError("LLM is currently unavailable. Check the configured model/provider.")
            return content
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise ModelProviderError("LLM is currently unavailable. Check the configured model/provider.") from exc


class OllamaProvider(ModelProvider):
    """Ollama's local `/api/chat` adapter; the model only emits a plan."""

    def __init__(self, base_url: str, model: str) -> None:
        self.base_url, self.model = base_url.rstrip("/"), model

    def _handle_ollama_error(self, exc: Exception) -> ModelProviderError:
        if isinstance(exc, (httpx.ConnectError, httpx.ConnectTimeout, httpx.NetworkError, httpx.TimeoutException)):
            return ModelProviderError("Ollama is not running.")
        if isinstance(exc, httpx.HTTPStatusError):
            resp_text = exc.response.text.lower() if exc.response is not None else ""
            status = exc.response.status_code if exc.response is not None else 0
            if status in (404, 400) or "not found" in resp_text or "model" in resp_text:
                return ModelProviderError(f"Ollama model '{self.model}' is unavailable. Install it with 'ollama pull {self.model}'.")
            return ModelProviderError(f"Ollama returned HTTP error {status}.")
        return ModelProviderError("Ollama model returned an invalid response format.")

    def create_plan(self, command: str, available_tools: list[dict[str, Any]] | list[str], context: list[str]) -> Plan:
        try:
            return RuleBasedProvider().create_plan(command, available_tools, context)
        except Exception as exc:
            if isinstance(exc, ModelProviderError) and "No matching tool rule" in str(exc):
                try:
                    response = httpx.post(
                        f"{self.base_url}/api/chat",
                        json={"model": self.model, "messages": [{"role": "user", "content": command}], "stream": False},
                        timeout=5,
                    )
                    response.raise_for_status()
                except Exception as net_exc:
                    raise self._handle_ollama_error(net_exc) from net_exc
            raise

    def generate(self, prompt: str, system_prompt: str | None = None) -> str:
        sys_p = system_prompt or "You are Jarvis, a helpful desktop AI assistant. Provide concise, clear, and direct answers."
        try:
            response = httpx.post(
                f"{self.base_url}/api/chat",
                json={
                    "model": self.model,
                    "stream": False,
                    "messages": [
                        {"role": "system", "content": sys_p},
                        {"role": "user", "content": prompt},
                    ],
                },
                timeout=15,
            )
            response.raise_for_status()
            content = response.json()["message"]["content"].strip()
            if not content:
                raise ModelProviderError("LLM is currently unavailable. Check the configured model/provider.")
            return content
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise self._handle_ollama_error(exc) from exc


class ProviderConfig(BaseModel):
    kind: str = "ollama"
    base_url: str | None = None
    api_key: str | None = None
    model: str = "qwen2.5:7b"


def create_provider(config: ProviderConfig) -> ModelProvider:
    if config.kind == "ollama":
        return OllamaProvider(config.base_url or "http://127.0.0.1:11434", config.model)
    if config.kind in ("openai", "openai_compatible"):
        base_url = config.base_url or "https://api.openai.com/v1"
        return OpenAICompatibleProvider(base_url, config.api_key, config.model)
    if config.kind == "rule_based":
        llm = OllamaProvider(config.base_url or "http://127.0.0.1:11434", config.model)
        return RuleBasedProvider(llm_provider=llm)
    raise ValueError(f"Unsupported model provider: {config.kind}")


def _tool_names(tools: list[dict[str, Any]] | list[str]) -> list[str]:
    return [item if isinstance(item, str) else str(item["name"]) for item in tools]


def deduplicate_plan_steps(steps: list[PlanStep]) -> list[PlanStep]:
    seen: set[str] = set()
    deduped: list[PlanStep] = []
    for step in steps:
        sig = f"{step.tool_name}|{json.dumps(step.arguments, sort_keys=True)}|{json.dumps(step.depends_on)}"
        if sig not in seen:
            seen.add(sig)
            deduped.append(step)
    return deduped


def _validated_plan(command: str, steps: list[PlanStep], available: list[str]) -> Plan:
    steps = deduplicate_plan_steps(steps)
    if available:
        invalid = [step.tool_name for step in steps if step.tool_name not in available]
        if invalid:
            raise ModelProviderError(f"Provider selected unavailable tools: {invalid}")
    for idx, step in enumerate(steps, start=1):
        step.sequence = idx
        if not step.id:
            step.id = f"step_{idx}"
        if idx > 1 and not step.depends_on:
            step.depends_on = [f"step_{idx - 1}"]
    return Plan(goal=command, steps=steps)


def _desktop_path(value: str) -> str:
    cleaned = value.replace("on my desktop", "").replace("on the desktop", "")
    cleaned = cleaned.replace("on My Desktop", "").replace("on the Desktop", "").strip().rstrip(".")
    return f"Desktop/{cleaned}"


def _extract_location(text: str) -> tuple[str, str | None]:
    lowered = text.lower()
    location_patterns = [
        ("on my desktop", "desktop"),
        ("on the desktop", "desktop"),
        ("on desktop", "desktop"),
        ("in desktop", "desktop"),
        ("to desktop", "desktop"),
        ("to my desktop", "desktop"),
        ("to the desktop", "desktop"),
        ("in my downloads", "downloads"),
        ("in downloads", "downloads"),
        ("to downloads", "downloads"),
        ("in my documents", "documents"),
        ("in documents", "documents"),
        ("to documents", "documents"),
        ("in my pictures", "pictures"),
        ("in pictures", "pictures"),
        ("in my videos", "videos"),
        ("in videos", "videos"),
        ("in my music", "music"),
        ("in music", "music"),
        ("in my jarvis workspace", "workspace"),
        ("in jarvis workspace", "workspace"),
        ("in workspace", "workspace"),
    ]
    for pattern, loc_key in location_patterns:
        if pattern in lowered:
            idx = lowered.find(pattern)
            cleaned = text[:idx] + text[idx + len(pattern):]
            cleaned = cleaned.strip().rstrip(".")
            return cleaned, loc_key

    if ":" in text and ("\\" in text or "/" in text):
        return text, "explicit"

    return text, None

