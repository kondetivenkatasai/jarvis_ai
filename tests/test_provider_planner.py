import httpx
import pytest

from jarvis.models.providers import (
    ModelProviderError,
    OllamaProvider,
    ProviderConfig,
    RuleBasedProvider,
    create_provider,
)
from jarvis.planning.planner import Planner


def test_provider_factory_and_rule_based_planner() -> None:
    assert isinstance(create_provider(ProviderConfig(kind="rule_based")), RuleBasedProvider)
    plan = Planner(RuleBasedProvider()).plan("calculate 2 + 2", ["calculator"], [])
    assert plan.steps[0].tool_name == "calculator"
    assert plan.steps[0].arguments == {"expression": "2 + 2"}


def test_rule_based_provider_creates_requested_multistep_plan() -> None:
    plan = RuleBasedProvider().create_plan(
        "Create a folder called JarvisTest, then create hello.py inside it, then write a Hello World program, then read the file and confirm its contents.",
        ["create_folder", "create_file", "filesystem_read"],
        [],
    )
    assert [step.tool_name for step in plan.steps] == ["create_folder", "create_file", "filesystem_read"]
    assert plan.steps[1].arguments["content"] == 'print("Hello World")'


def test_ollama_unavailable_has_actionable_error(monkeypatch) -> None:
    def unavailable(*args, **kwargs):
        raise httpx.ConnectError("connection refused")

    monkeypatch.setattr(httpx, "post", unavailable)
    with pytest.raises(ModelProviderError, match="Ollama is not running"):
        OllamaProvider("http://127.0.0.1:11434", "missing-model").create_plan("test", [], [])
