from __future__ import annotations

import re
from typing import NamedTuple

from jarvis.domain.memory import MemoryCategory


class MemoryIntentResult(NamedTuple):
    intent: str  # "REMEMBER" | "FORGET" | "SEARCH_MEMORY" | "UPDATE_MEMORY" | "NORMAL"
    category: MemoryCategory | None
    key: str | None
    value: str | None


def parse_memory_intent(command: str) -> MemoryIntentResult:
    """Analyze a user command to detect explicit memory actions.

    Categorizes intent into REMEMBER, FORGET, SEARCH_MEMORY, UPDATE_MEMORY, or NORMAL.
    """
    text = command.strip()
    lowered = text.lower().rstrip(".")

    # 1. SEARCH MEMORY INTENT
    # Alias question: "What does PrepMap mean?"
    m_alias = re.search(r"^(?:what does|what\'s|what is) (.+) mean\??$", lowered)
    if m_alias:
        target_key = m_alias.group(1).strip()
        return MemoryIntentResult("SEARCH_MEMORY", MemoryCategory.ALIAS, target_key, None)

    # Summary questions: "What do you remember about me?", "Show my memories"
    summary_terms = (
        "what do you remember about me", "show my memories", "list my memories",
        "show memories", "list memories", "what do you remember", "what are my memories",
        "what are my preferences"
    )
    if any(lowered.startswith(t) or lowered == t for t in summary_terms):
        return MemoryIntentResult("SEARCH_MEMORY", None, text, None)

    # Key-specific questions: "What is my name?", "What is my main project?", "Where is my main project?", "Do you remember my name?"
    question_patterns = [
        r"^(?:what is|what\'s|where is|tell me|show me) (?:my |the |our |stored )?(.+?)\??$",
        r"^(?:do you remember) (?:my |the |our |stored )?(.+?)\??$",
        r"^(?:what do you remember about) (?:my |the |our |stored )?(.+?)\??$",
    ]

    # Exclude system/developer version queries, project inspection, and weather/time from memory search
    dev_version_terms = (
        "version", "python", "node", "git", "npm", "docker", "java",
        "weather", "time", "clock", "type of project", "project structure", "project type", "inspect"
    )

    for pattern in question_patterns:
        m = re.search(pattern, lowered)
        if m:
            extracted_key = m.group(1).strip()
            if any(term in lowered for term in dev_version_terms):
                continue
            if not any(char in extracted_key for char in ("*", "/", "+", "-", "=")) and not extracted_key.isdigit():
                explicit_my = any(p in lowered for p in ("my ", "our ", "stored ", "saved "))
                has_mem_key = any(k in extracted_key for k in ("name", "project", "main project", "alias", "preference", "stored", "memory", "memories", "prepmap"))
                if explicit_my or has_mem_key:
                    return MemoryIntentResult("SEARCH_MEMORY", None, extracted_key, None)

    # 2. FORGET INTENT
    if lowered.startswith(("forget ", "delete memory ", "remove memory ")):
        rest = text
        for prefix in ("forget everything about ", "forget my ", "forget the ", "forget ", "delete memory ", "remove memory "):
            if lowered.startswith(prefix):
                rest = text[len(prefix):].strip().rstrip(".")
                break
        clean_key = rest.replace(" alias", "").replace(" project", "").strip()
        return MemoryIntentResult("FORGET", None, clean_key, None)

    # 3. UPDATE MEMORY INTENT
    if lowered.startswith(("update ", "change ")) and (" to " in lowered or " is now " in lowered):
        sep = " to " if " to " in lowered else " is now "
        parts = text.split(sep, 1)
        target_part = parts[0]
        for p in ("update my ", "update the ", "update ", "change my ", "change the ", "change "):
            if target_part.lower().startswith(p):
                target_part = target_part[len(p):].strip()
                break
        val = parts[1].strip().rstrip(".")
        cat = _infer_category(target_part, val)
        return MemoryIntentResult("UPDATE_MEMORY", cat, target_part, val)

    # 4. REMEMBER INTENT
    if lowered.startswith(("remember ", "remember that ", "save memory ")):
        rest = text
        for p in ("remember that ", "remember ", "save memory "):
            if lowered.startswith(p):
                rest = text[len(p):].strip()
                break

        rest_low = rest.lower().rstrip(".")

        # Pattern: "X means Y" or "X is Y" or "my X is Y"
        if " means " in rest_low:
            parts = rest.split(" means ", 1)
            k, v = parts[0].strip(), parts[1].strip().rstrip(".")
            return MemoryIntentResult("REMEMBER", MemoryCategory.ALIAS, k, v)

        if " is " in rest_low or " = " in rest_low or " -> " in rest_low:
            sep = " is " if " is " in rest_low else (" = " if " = " in rest_low else " -> ")
            parts = rest.split(sep, 1)
            k, v = parts[0].strip(), parts[1].strip().rstrip(".")
            for p in ("my ", "the ", "our "):
                if k.lower().startswith(p):
                    k = k[len(p):].strip()
            cat = _infer_category(k, v)
            return MemoryIntentResult("REMEMBER", cat, k, v)

        # Fallback to key-value extraction
        cat = _infer_category(rest, rest)
        return MemoryIntentResult("REMEMBER", cat, rest, rest)

    return MemoryIntentResult("NORMAL", None, None, None)


def _infer_category(key: str, value: str) -> MemoryCategory:
    """Infer memory category based on key and value strings."""
    combined = f"{key} {value}".lower()
    if any(term in combined for term in ("http://", "https://", "app", "website", "url", "means", "link")):
        return MemoryCategory.ALIAS
    if any(term in combined for term in ("project", "repo", "repository", "codebase", "fastapi", "react", "path")):
        return MemoryCategory.PROJECT
    if any(term in combined for term in ("prefer", "preference", "like", "favorite", "style")):
        return MemoryCategory.USER_PREFERENCE
    if any(term in combined for term in ("name", "name is", "live in", "city", "email", "age")):
        return MemoryCategory.USER_FACT
    return MemoryCategory.USER_FACT
