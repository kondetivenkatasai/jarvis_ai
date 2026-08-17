from unittest.mock import MagicMock, patch

import pytest

from jarvis.agents.specialists import AgentRouter, RequestIntent
from jarvis.application.factory import create_runtime
from jarvis.config import Settings
from jarvis.models.providers import (
    ModelProvider,
    ModelProviderError,
    OllamaProvider,
    ProviderConfig,
    RuleBasedProvider,
    create_provider,
)
from jarvis.voice.controller import VoiceController


def test_default_provider_can_be_created():
    """Test 1: Default ProviderConfig creates a concrete provider without abstract class error."""
    config = ProviderConfig()
    provider = create_provider(config)
    assert isinstance(provider, ModelProvider)
    assert hasattr(provider, "generate")
    assert not isinstance(provider, type)


def test_rule_based_provider_is_not_used_as_llm_if_not_concrete():
    """Test 2: RuleBasedProvider requires an underlying LLM provider for text generation."""
    config_ollama = ProviderConfig(kind="ollama")
    provider_ollama = create_provider(config_ollama)
    assert isinstance(provider_ollama, OllamaProvider)

    standalone_rule_provider = RuleBasedProvider()
    with pytest.raises(ModelProviderError):
        standalone_rule_provider.generate("What is an LLM?")

    mock_llm = MagicMock(spec=ModelProvider)
    mock_llm.generate.return_value = "Delegated response"
    wrapped_rule_provider = RuleBasedProvider(llm_provider=mock_llm)
    assert wrapped_rule_provider.generate("What is an LLM?") == "Delegated response"


def test_normal_llm_generates_real_answer(tmp_path):
    """Test 3: RequestIntent.NORMAL_LLM generates real answer through configured provider."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", model_provider="ollama")
    with create_runtime(settings) as runtime:
        with patch.object(runtime.planner.provider, "generate", return_value="LLMs are Large Language Models trained on vast amounts of text."):
            intent = AgentRouter().classify_intent("What is an LLM?")
            assert intent == RequestIntent.NORMAL_LLM

            tool = runtime.tools.get("answer")
            parsed = tool.parse_arguments({"question": "What is an LLM?"})
            tool_result = tool.execute(parsed)
            assert tool_result.success
            assert "LLMs are Large Language Models" in tool_result.content


def test_web_search_uses_real_llm_for_summary(tmp_path):
    """Test 4: RequestIntent.WEB_SEARCH uses configured provider generate for summary."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", model_provider="ollama")
    with create_runtime(settings) as runtime:
        with patch.object(runtime.planner.provider, "generate", return_value="React 19 is the latest version featuring Server Components."):
            intent = AgentRouter().classify_intent("What is the latest React version?")
            assert intent == RequestIntent.WEB_SEARCH

            tool = runtime.tools.get("web_search")
            parsed = tool.parse_arguments({"query": "What is the latest React version?"})
            tool_result = tool.execute(parsed)
            assert tool_result.success
            assert "React 19" in tool_result.content


def test_gui_minimized_startup(tmp_path):
    """Test 5: GUI runtime can initialize using default provider without abstract-class error."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    with create_runtime(settings) as runtime:
        assert runtime is not None
        assert runtime.planner is not None
        assert runtime.planner.provider is not None


def test_startup_does_not_execute_tasks(tmp_path):
    """Test 6: Startup does not execute tasks."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    with create_runtime(settings) as runtime:
        records = runtime.store.list_tasks()
        assert len(records) == 0


def test_startup_does_not_open_calculator(monkeypatch, tmp_path):
    """Test 7: Startup does not open calculator."""
    opened = []
    monkeypatch.setattr("subprocess.Popen", lambda *args, **kwargs: opened.append(args))
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    with create_runtime(settings):
        pass
    assert len(opened) == 0


def test_startup_does_not_open_chrome(monkeypatch, tmp_path):
    """Test 8: Startup does not open Chrome."""
    opened = []
    monkeypatch.setattr("subprocess.Popen", lambda *args, **kwargs: opened.append(args))
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    with create_runtime(settings):
        pass
    assert len(opened) == 0


def test_voice_starts_ready(tmp_path):
    """Test 9: VoiceController initializes ready without auto-recording."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    with create_runtime(settings) as runtime:
        controller = VoiceController(runtime, settings)
        assert controller.state == "READY"
        assert controller.active_session is False


def test_default_ollama_model_is_qwen():
    """Verify default Settings and ProviderConfig use ollama and qwen2.5:7b."""
    settings = Settings()
    config = ProviderConfig()
    assert settings.model_provider == "ollama"
    assert settings.model_name == "qwen2.5:7b"
    assert config.model == "qwen2.5:7b"


def test_ollama_provider_uses_configured_model():
    """Verify OllamaProvider uses configured model_name and does not hardcode another model."""
    provider = OllamaProvider("http://127.0.0.1:11434", "qwen2.5:7b")
    assert provider.model == "qwen2.5:7b"

    created = create_provider(ProviderConfig(kind="ollama", model="custom-model"))
    assert isinstance(created, OllamaProvider)
    assert created.model == "custom-model"


def test_create_runtime_with_default_settings(tmp_path):
    """Verify create_runtime initializes with default settings without TypeError."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    with create_runtime(settings) as runtime:
        assert runtime is not None
        assert isinstance(runtime.planner.provider, (OllamaProvider, RuleBasedProvider))
        if isinstance(runtime.planner.provider, RuleBasedProvider):
            assert isinstance(runtime.planner.provider.llm_provider, OllamaProvider)
        assert runtime.planner.provider.model == "qwen2.5:7b"


def test_normal_question_uses_ollama(tmp_path):
    """Mock Ollama and verify 'What is an LLM?' is sent through concrete OllamaProvider."""
    import httpx
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", model_provider="ollama")

    def mock_post(url, *args, **kwargs):
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status = MagicMock()
        json_body = kwargs.get("json", {})
        if json_body.get("format") == "json":
            resp.json.return_value = {
                "message": {
                    "content": '{"goal": "What is an LLM?", "steps": [{"description": "Answer question", "tool_name": "answer", "arguments": {"question": "What is an LLM?"}}]}'
                }
            }
        else:
            resp.json.return_value = {
                "message": {
                    "content": "An LLM is a Large Language Model."
                }
            }
        return resp

    with patch.object(httpx, "post", side_effect=mock_post) as patched_post:
        with create_runtime(settings) as runtime:
            res = runtime.run("What is an LLM?")
            assert res.task.state.value == "completed"
            assert patched_post.called
            post_json = patched_post.call_args[1].get("json", {})
            assert post_json.get("model") == "qwen2.5:7b"


def test_web_search_still_works(tmp_path):
    """Verify web search routing remains intact."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    with create_runtime(settings) as runtime:
        intent = runtime.router.classify_intent("Search the web for latest AI news.")
        assert intent == RequestIntent.WEB_SEARCH


def test_browser_multistep_routing_still_works(tmp_path):
    """Verify complex browser query reaches autonomous / browser planner."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    cmd = "Open Chrome and search for YouTube and click on the first result then search for React tutorials"
    with create_runtime(settings) as runtime:
        intent = runtime.router.classify_intent(cmd)
        assert intent in (RequestIntent.AUTONOMOUS_GOAL, RequestIntent.TOOL_ACTION, RequestIntent.WEB_SEARCH)


def test_ollama_missing_model_error_reporting():
    """Verify unavailable Ollama model reports explicit pull message instead of server down."""
    import httpx
    provider = OllamaProvider("http://127.0.0.1:11434", "qwen2.5:7b")

    mock_resp = MagicMock()
    mock_resp.status_code = 404
    mock_resp.text = '{"error":"model \'qwen2.5:7b\' not found"}'
    err = httpx.HTTPStatusError("Not Found", request=MagicMock(), response=mock_resp)

    with patch.object(httpx, "post", side_effect=err):
        with pytest.raises(ModelProviderError) as exc_info:
            provider.generate("Hello")
        assert "Ollama model 'qwen2.5:7b' is unavailable. Install it with 'ollama pull qwen2.5:7b'." in str(exc_info.value)

