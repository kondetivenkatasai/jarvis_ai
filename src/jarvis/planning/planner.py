from typing import Any

from jarvis.domain.models import Plan
from jarvis.models.providers import ModelProvider


class Planner:
    def __init__(self, provider: ModelProvider) -> None:
        self.provider = provider

    def plan(
        self,
        command: str,
        available_tools: list[dict[str, Any]],
        conversation_context: list[str],
        guidance: str = "",
        semantic_memories: list[tuple[str, str, float]] | None = None,
    ) -> Plan:
        context = list(conversation_context)
        if semantic_memories:
            mem_text = "\n".join(f"- {k}: {v}" for k, v, _ in semantic_memories)
            context.append(f"Relevant recalled memories:\n{mem_text}")
        if guidance:
            context.append(f"agent guidance: {guidance}")

        plan = self.provider.create_plan(command, available_tools, context)
        if not plan.steps:
            raise ValueError("A plan must contain at least one step")
        return plan

    def replan(
        self,
        command: str,
        available_tools: list[dict[str, Any]],
        execution_history: list[dict[str, Any]],
        failure_reason: str,
        conversation_context: list[str] | None = None,
    ) -> Plan:
        """Generate a revised alternative plan based on execution history and failure error."""
        history_summary = "\n".join(
            f"Step {h.get('step', i+1)}: {h.get('tool_name')} args={h.get('arguments')} -> {'SUCCESS' if h.get('success') else 'FAILED: ' + str(h.get('error'))}"
            for i, h in enumerate(execution_history)
        )
        prompt = (
            f"Task: {command}\n"
            f"Previous execution history:\n{history_summary}\n"
            f"Execution failed due to: {failure_reason}\n"
            "Generate an alternative plan avoiding the exact failed parameters or tools."
        )
        context = list(conversation_context or [])
        plan = self.provider.create_plan(prompt, available_tools, context)
        if not plan.steps:
            raise ValueError("A revised plan must contain at least one step")
        return plan
