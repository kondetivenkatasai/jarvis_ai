from __future__ import annotations

import logging
import re
from typing import Any

from jarvis.autonomy.goal import Goal
from jarvis.memory.manager import MemoryManager
from jarvis.memory.vector_memory import VectorMemoryStore
from jarvis.storage.sqlite import SQLiteStore

logger = logging.getLogger("jarvis.autonomy.context")


class ContextResolver:
    """Resolves target paths, parameters, and relevant stored memories for autonomous execution.

    Enforces Explicit Instruction Precedence: Current user prompt parameters strictly override
    recalled memory defaults.
    """

    def __init__(self, store: SQLiteStore, vector_store: VectorMemoryStore | None = None) -> None:
        self.store = store
        self.vector_store = vector_store or VectorMemoryStore(store)
        self.memory_manager = MemoryManager(store, self.vector_store)

    def resolve_context(self, goal: Goal, user_command: str) -> dict[str, Any]:
        context: dict[str, Any] = {}
        recalled_memories: list[dict[str, Any]] = []

        # 1. Query vector/structured memory for relevant items (top-k=3)
        try:
            vector_results = self.vector_store.similarity_search(user_command, top_k=3)
            for k, v, sim in vector_results:
                if sim >= 0.3:
                    recalled_memories.append({"key": k, "value": v, "similarity": sim})
        except Exception as exc:
            logger.warning("Vector memory retrieval warning: %s", exc)

        # 2. Check alias memory in MemoryManager
        resolved_alias = self.memory_manager.resolve_alias(user_command)
        if resolved_alias:
            context["resolved_alias"] = resolved_alias

        # 3. Detect explicit targets in current command (Explicit Instruction Precedence)
        explicit_path = self._extract_explicit_path(user_command)
        if explicit_path:
            context["target_path"] = explicit_path
            logger.info("EXPLICIT_INSTRUCTION_OVERRIDE path=%s", explicit_path)
        elif resolved_alias:
            context["target_path"] = resolved_alias
        else:
            # Fall back to recalled memory for project/target path if not explicitly supplied
            main_proj = self.store.get_record_by_key("main_project") or self.store.get_record_by_key("project")
            if main_proj:
                context["target_path"] = main_proj.get("value")

        context["recalled_memories"] = recalled_memories
        goal.relevant_memory = recalled_memories
        goal.context.update(context)
        return context

    def _extract_explicit_path(self, text: str) -> str | None:
        r"""Extract explicit Windows file paths (e.g. C:\Temp\TestProject, D:\Jarvis) from prompt text."""
        match = re.search(r"([a-zA-Z]:[\\/][^,\s'\"]+)", text)
        if match:
            return match.group(1).rstrip(".")
        return None
