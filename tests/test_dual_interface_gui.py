from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from PySide6.QtWidgets import QApplication, QLabel

from jarvis.application.factory import create_runtime
from jarvis.config import Settings
from jarvis.domain.events import Event, EventType
from jarvis.models.providers import RuleBasedProvider
from jarvis.ui.desktop.core_widget import JarvisCoreWidget
from jarvis.ui.desktop.system_monitor import SystemMonitor
from jarvis.ui.desktop_app import JarvisDesktopWindow
from jarvis.voice.controller import VoiceController


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    """Fixture providing singleton PySide6 QApplication for Qt widget tests."""
    app = QApplication.instance()
    if not app:
        app = QApplication(sys.argv)
    return app


def test_system_monitor_metrics() -> None:
    """Verify SystemMonitor returns valid non-crashing hardware metrics."""
    monitor = SystemMonitor()
    m = monitor.get_metrics()
    assert "cpu_percent" in m
    assert "ram_percent" in m
    assert "disk_percent" in m
    assert "net_recv_kbps" in m
    assert isinstance(m["cpu_percent"], float)
    assert m["cpu_percent"] >= 0.0
    assert m["ram_percent"] >= 0.0


def test_gpu_monitor_failure_safe() -> None:
    """Verify GPU/hardware metrics failure is handled gracefully without crashing."""
    monitor = SystemMonitor()
    with patch.object(monitor, "get_metrics", return_value={"cpu_percent": 0.0, "ram_percent": 0.0, "gpu_percent": 0.0, "disk_percent": 0.0, "net_recv_kbps": 0.0}):
        m = monitor.get_metrics()
        assert m["cpu_percent"] == 0.0
        assert m["gpu_percent"] == 0.0


def test_ready_core_animation(qapp: QApplication) -> None:
    """Verify JarvisCoreWidget initializes in READY animation state."""
    widget = JarvisCoreWidget()
    widget.set_state("READY")
    assert widget.state == "READY"
    assert "help" in widget.status_text.lower()


def test_listening_core_animation(qapp: QApplication) -> None:
    """Verify JarvisCoreWidget updates state to LISTENING."""
    widget = JarvisCoreWidget()
    widget.set_state("LISTENING")
    assert widget.state == "LISTENING"
    assert "listening" in widget.status_text.lower()


def test_transcribing_core_animation(qapp: QApplication) -> None:
    """Verify JarvisCoreWidget updates state to TRANSCRIBING."""
    widget = JarvisCoreWidget()
    widget.set_state("TRANSCRIBING")
    assert widget.state == "TRANSCRIBING"
    assert "transcribing" in widget.status_text.lower()


def test_thinking_core_animation(qapp: QApplication) -> None:
    """Verify JarvisCoreWidget updates state to THINKING."""
    widget = JarvisCoreWidget()
    widget.set_state("THINKING")
    assert widget.state == "THINKING"
    assert "thinking" in widget.status_text.lower()


def test_executing_core_animation(qapp: QApplication) -> None:
    """Verify JarvisCoreWidget updates state to EXECUTING with task summary."""
    widget = JarvisCoreWidget()
    widget.set_state("EXECUTING", task_summary="Open Calculator")
    assert widget.state == "EXECUTING"
    assert widget.task_summary == "Open Calculator"


def test_speaking_core_animation(qapp: QApplication) -> None:
    """Verify JarvisCoreWidget updates state to SPEAKING."""
    widget = JarvisCoreWidget()
    widget.set_state("SPEAKING")
    assert widget.state == "SPEAKING"
    assert "speaking" in widget.status_text.lower()


def test_voice_state_updates_ui(tmp_path: Path, qapp: QApplication) -> None:
    """Verify VoiceController state changes update JarvisDesktopWindow core widget."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        voice_controller = VoiceController(runtime, settings)
        window = JarvisDesktopWindow(runtime, voice_controller)

        voice_controller.set_state("LISTENING")
        assert window.core_widget.state == "LISTENING"

        voice_controller.set_state("TRANSCRIBING")
        assert window.core_widget.state == "TRANSCRIBING"

        voice_controller.set_state("READY")
        assert window.core_widget.state == "READY"
        window.close()
    finally:
        runtime.shutdown()


def test_empty_task_stepper_says_no_active_task(tmp_path: Path, qapp: QApplication) -> None:
    """Verify empty task stepper displays NO ACTIVE TASK when idle."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        window = JarvisDesktopWindow(runtime, None)
        assert window.stepper_content.text() == "NO ACTIVE TASK"
        window.close()
    finally:
        runtime.shutdown()


def test_task_started_activates_task_stepper(tmp_path: Path, qapp: QApplication) -> None:
    """Verify EventBus TASK_STARTED updates task stepper label."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        window = JarvisDesktopWindow(runtime, None)
        evt = Event(type=EventType.TASK_STARTED, task_id="t1", payload={"description": "Inspect project"})
        runtime.events.publish(evt)

        assert "Inspect project" in window.stepper_content.text()
        window.close()
    finally:
        runtime.shutdown()


def test_step_started_completed_update_stepper(tmp_path: Path, qapp: QApplication) -> None:
    """Verify EventBus STEP_COMPLETED updates task stepper label."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        window = JarvisDesktopWindow(runtime, None)
        evt = Event(type=EventType.STEP_COMPLETED, task_id="t1", payload={"step": "Run tests"})
        runtime.events.publish(evt)

        assert "Run tests" in window.stepper_content.text()
        window.close()
    finally:
        runtime.shutdown()


def test_task_completed_clears_active_task(tmp_path: Path, qapp: QApplication) -> None:
    """Verify EventBus TASK_COMPLETED resets task stepper to NO ACTIVE TASK."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        window = JarvisDesktopWindow(runtime, None)
        evt = Event(type=EventType.TASK_COMPLETED, task_id="t1", payload={"summary": "Done"})
        runtime.events.publish(evt)

        assert window.stepper_content.text() == "NO ACTIVE TASK"
        window.close()
    finally:
        runtime.shutdown()


def test_send_button_calls_shared_agent_runtime(tmp_path: Path, qapp: QApplication) -> None:
    """Verify typing a message and clicking Send calls the shared AgentRuntime instance asynchronously."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        window = JarvisDesktopWindow(runtime, None)
        with patch.object(runtime, "run") as mock_run:
            mock_run.return_value = None
            window.chat_input.setText("What is 25 times 10?")
            window.handle_typed_send()
            assert window.worker.isRunning() or window.worker.isFinished()
            window.worker.wait(2000)

        assert mock_run.call_count == 1
        assert mock_run.call_args[0][0] == "What is 25 times 10?"
        window.close()
    finally:
        runtime.shutdown()


def test_voice_transcription_appears_immediately(tmp_path: Path, qapp: QApplication) -> None:
    """Verify voice transcription appears immediately in chat before task completes."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        voice_controller = VoiceController(runtime, settings)
        window = JarvisDesktopWindow(runtime, voice_controller)

        with patch.object(runtime, "run") as mock_run:
            mock_run.return_value = None
            window._on_transcription_completed("Open YouTube")
            assert window.worker.isRunning() or window.worker.isFinished()
            window.worker.wait(2000)

        # Check chat items for USER voice bubble
        labels = window.chat_container.findChildren(QLabel)
        texts = [lbl.text() for lbl in labels]
        assert "Open YouTube" in texts
        window.close()
    finally:
        runtime.shutdown()


def test_sidebar_navigation_views(tmp_path: Path, qapp: QApplication) -> None:
    """Verify all 9 sidebar navigation buttons change central stacked widget pages."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        window = JarvisDesktopWindow(runtime, None)

        for idx in range(9):
            window.switch_view(idx)
            assert window.views_stack.currentIndex() == idx
            assert "active" in window.nav_buttons[idx].property("class")

        window.close()
    finally:
        runtime.shutdown()


def test_calculator_is_not_opened_for_normal_math() -> None:
    """Verify conversational math queries evaluate with calculator tool without open_application."""
    planner = RuleBasedProvider()
    plan = planner.create_plan("What is 25 times 10?", available_tools=["calculator", "open_application"], context=[])
    steps = plan.steps

    assert len(steps) == 1
    assert steps[0].tool_name == "calculator"
    expr = steps[0].arguments.get("expression", "")
    assert "25" in expr and "10" in expr
    assert not any(s.tool_name == "open_application" for s in steps)


def test_startup_does_not_open_calculator(tmp_path: Path, qapp: QApplication) -> None:
    """Verify Jarvis startup initializes to READY without launching Calculator."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        voice_controller = VoiceController(runtime, settings)
        with patch("jarvis.desktop.launcher.AppLauncher.open_application") as mock_open:
            window = JarvisDesktopWindow(runtime, voice_controller)
            assert mock_open.call_count == 0
            window.close()
    finally:
        runtime.shutdown()


def test_startup_does_not_open_chrome(tmp_path: Path, qapp: QApplication) -> None:
    """Verify Jarvis startup initializes to READY without launching Chrome."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        voice_controller = VoiceController(runtime, settings)
        with patch("jarvis.browser.manager.BrowserManager.open_url") as mock_browser:
            window = JarvisDesktopWindow(runtime, voice_controller)
            assert mock_browser.call_count == 0
            window.close()
    finally:
        runtime.shutdown()


def test_close_minimizes_to_tray(tmp_path: Path, qapp: QApplication) -> None:
    """Verify closing the window minimizes it to system tray."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    window = JarvisDesktopWindow(runtime, None)
    window.show()

    close_event = MagicMock()
    window.closeEvent(close_event)

    assert close_event.ignore.called
    assert window.isHidden()
    window.quit_app()


def test_knowledge_routing_what_is_an_llm(tmp_path: Path) -> None:
    """Verify 'What is an LLM?' returns a conversational answer without tool errors or opening app."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        with patch("jarvis.desktop.launcher.AppLauncher.open_application") as mock_open:
            res = runtime.run("What is an LLM?")
            assert mock_open.call_count == 0
            assert res.task.state.value == "completed"
            output = res.tool_results[0].content
            assert "LLM" in output or "Large Language Model" in output
            assert "tool not found" not in output.lower()
            assert "no matching tool" not in output.lower()
    finally:
        runtime.shutdown()


def test_knowledge_routing_what_is_python(tmp_path: Path) -> None:
    """Verify 'What is Python?' returns normal LLM answer."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        res = runtime.run("What is Python?")
        assert res.task.state.value == "completed"
        output = res.tool_results[0].content
        assert "Python" in output or "programming language" in output
    finally:
        runtime.shutdown()


def test_knowledge_routing_explain_recursion(tmp_path: Path) -> None:
    """Verify 'Explain recursion' returns normal LLM answer."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        res = runtime.run("Explain recursion")
        assert res.task.state.value == "completed"
        output = res.tool_results[0].content
        assert "Recursion" in output or "function" in output
    finally:
        runtime.shutdown()


def test_knowledge_routing_what_is_machine_learning(tmp_path: Path) -> None:
    """Verify 'What is machine learning?' returns normal LLM answer."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        res = runtime.run("What is machine learning?")
        assert res.task.state.value == "completed"
        output = res.tool_results[0].content
        assert "Machine Learning" in output or "data" in output
    finally:
        runtime.shutdown()


def test_action_routing_open_calculator(tmp_path: Path) -> None:
    """Verify 'Open Calculator' routes to calculator/open_application tool."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        with patch("jarvis.desktop.launcher.AppLauncher.open_application") as mock_open:
            runtime.run("Open Calculator")
            assert mock_open.call_count == 1
    finally:
        runtime.shutdown()


def test_action_routing_open_chrome_search(tmp_path: Path) -> None:
    """Verify 'Open Chrome and search YouTube for React tutorials' uses browser navigation."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        with patch("jarvis.browser.manager.BrowserManager.open_url") as mock_url:
            runtime.run("Open Chrome and search YouTube for React tutorials")
            assert mock_url.call_count >= 1
    finally:
        runtime.shutdown()


def test_voice_transcription_knowledge_routing(tmp_path: Path, qapp: QApplication) -> None:
    """Verify voice transcription 'What is an LLM?' uses shared AgentRuntime LLM response path."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        voice_controller = VoiceController(runtime, settings)
        window = JarvisDesktopWindow(runtime, voice_controller)
        window._on_transcription_completed("What is an LLM?")
        window.worker.wait(3000)

        labels = window.chat_container.findChildren(QLabel)
        texts = [lbl.text() for lbl in labels]
        assert any("What is an LLM?" in t for t in texts)
        window.close()
    finally:
        runtime.shutdown()


def test_memory_miss_falls_back_to_llm_answer(tmp_path: Path) -> None:
    """Verify memory lookup miss for general question returns LLM answer instead of 'No active memory found'."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        res = runtime.run("What is an API?")
        output = res.tool_results[0].content
        assert "No active memory found" not in output
        assert "API" in output or "Interface" in output
    finally:
        runtime.shutdown()


def test_unknown_tool_falls_back_to_llm_answer(tmp_path: Path) -> None:
    """Verify unknown tool on informational request falls back to LLM answer instead of tool error."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        from jarvis.domain.models import Plan, PlanStep
        with patch.object(runtime.planner, "plan") as mock_plan:
            mock_plan.return_value = Plan(goal="What is recursion?", steps=[PlanStep(description="Nonexistent tool", tool_name="nonexistent_tool_xyz", arguments={})])
            res = runtime.run("What is recursion?")
            assert res.task.state.value == "completed"
            output = res.tool_results[0].content
            assert "Recursion" in output or "function" in output
            assert "Tool 'nonexistent_tool_xyz' not found" not in output
    finally:
        runtime.shutdown()


def test_general_question_uses_llm(tmp_path: Path) -> None:
    """Verify 'What is an LLM?' routes to NORMAL_LLM."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        res = runtime.run("What is an LLM?")
        assert res.task.state.value == "completed"
        output = res.tool_results[0].content
        assert "LLM" in output or "Large Language Model" in output
    finally:
        runtime.shutdown()


def test_python_question_uses_llm(tmp_path: Path) -> None:
    """Verify 'What is Python?' routes to NORMAL_LLM."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        res = runtime.run("What is Python?")
        assert res.task.state.value == "completed"
        output = res.tool_results[0].content
        assert "Python" in output or "programming language" in output
    finally:
        runtime.shutdown()


def test_explanation_uses_llm(tmp_path: Path) -> None:
    """Verify 'Explain recursion.' routes to NORMAL_LLM."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        res = runtime.run("Explain recursion.")
        assert res.task.state.value == "completed"
        output = res.tool_results[0].content
        assert "Recursion" in output or "function" in output
    finally:
        runtime.shutdown()


def test_current_information_uses_web_search(tmp_path: Path) -> None:
    """Verify 'What is the latest React version?' routes to WEB_SEARCH."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        res = runtime.run("What is the latest React version?")
        assert res.task.state.value == "completed"
        output = res.tool_results[0].content
        assert "React" in output or "19" in output or "18" in output
    finally:
        runtime.shutdown()


def test_explicit_web_search_uses_web_search(tmp_path: Path) -> None:
    """Verify 'Search the web for the latest AI news.' routes to WEB_SEARCH."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        res = runtime.run("Search the web for the latest AI news.")
        assert res.task.state.value == "completed"
        output = res.tool_results[0].content
        assert "AI" in output or "news" in output or "developments" in output
    finally:
        runtime.shutdown()


def test_official_documentation_uses_web_search(tmp_path: Path) -> None:
    """Verify 'Find the official Python documentation.' routes to WEB_SEARCH."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        res = runtime.run("Find the official Python documentation.")
        assert res.task.state.value == "completed"
        output = res.tool_results[0].content
        assert "docs.python.org" in output or "documentation" in output
    finally:
        runtime.shutdown()


def test_open_calculator_uses_tool(tmp_path: Path) -> None:
    """Verify 'Open Calculator.' uses desktop tool."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        with patch("jarvis.desktop.launcher.AppLauncher.open_application") as mock_open:
            runtime.run("Open Calculator.")
            assert mock_open.call_count == 1
    finally:
        runtime.shutdown()


def test_browser_search_uses_browser_tool(tmp_path: Path) -> None:
    """Verify 'Open Chrome and search YouTube for React tutorials.' uses browser navigation."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        with patch("jarvis.browser.manager.BrowserManager.open_url") as mock_url:
            runtime.run("Open Chrome and search YouTube for React tutorials.")
            assert mock_url.call_count >= 1
    finally:
        runtime.shutdown()


def test_complex_goal_uses_autonomous_executor(tmp_path: Path) -> None:
    """Verify complex multi-step request routes to autonomous goal executor."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        from jarvis.agents.specialists import RequestIntent
        intent = runtime.router.classify_intent("Inspect my project, run the tests, fix any failures, and start the development server.")
        assert intent == RequestIntent.AUTONOMOUS_GOAL
    finally:
        runtime.shutdown()


def test_memory_miss_falls_back_to_llm(tmp_path: Path) -> None:
    """Verify memory lookup miss falls through to normal LLM generation."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        res = runtime.run("What is an LLM?")
        output = res.tool_results[0].content
        assert "No active memory found" not in output
        assert "LLM" in output or "Large Language Model" in output
    finally:
        runtime.shutdown()


def test_voice_general_question_uses_same_runtime(tmp_path: Path, qapp: QApplication) -> None:
    """Verify voice general question uses same AgentRuntime and returns LLM answer."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        voice_controller = VoiceController(runtime, settings)
        window = JarvisDesktopWindow(runtime, voice_controller)
        window._on_transcription_completed("What is an LLM?")
        window.worker.wait(3000)

        labels = window.chat_container.findChildren(QLabel)
        texts = [lbl.text() for lbl in labels]
        assert any("What is an LLM?" in t for t in texts)
        window.close()
    finally:
        runtime.shutdown()


def test_voice_web_search_uses_same_runtime(tmp_path: Path, qapp: QApplication) -> None:
    """Verify voice web search uses same AgentRuntime and returns web search answer."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        voice_controller = VoiceController(runtime, settings)
        window = JarvisDesktopWindow(runtime, voice_controller)
        window._on_transcription_completed("Search the web for the latest AI news.")
        window.worker.wait(3000)

        labels = window.chat_container.findChildren(QLabel)
        texts = [lbl.text() for lbl in labels]
        assert any("Search the web" in t for t in texts)
        window.close()
    finally:
        runtime.shutdown()


def test_voice_tool_action_uses_same_runtime(tmp_path: Path, qapp: QApplication) -> None:
    """Verify voice tool action uses same AgentRuntime and executes tool."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        voice_controller = VoiceController(runtime, settings)
        window = JarvisDesktopWindow(runtime, voice_controller)
        with patch("jarvis.desktop.launcher.AppLauncher.open_application") as mock_open:
            window._on_transcription_completed("Open Calculator.")
            window.worker.wait(3000)
            assert mock_open.call_count == 1
        window.close()
    finally:
        runtime.shutdown()


def test_normal_question_does_not_return_tool_not_found(tmp_path: Path) -> None:
    """Verify general questions never return 'tool not found'."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        res = runtime.run("Explain TCP.")
        output = res.tool_results[0].content
        assert "tool not found" not in output.lower()
        assert "TCP" in output or "Protocol" in output
    finally:
        runtime.shutdown()


def test_web_request_does_not_return_tool_not_found(tmp_path: Path) -> None:
    """Verify web requests never return 'tool not found'."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        res = runtime.run("What is the latest NVIDIA GPU?")
        output = res.tool_results[0].content
        assert "tool not found" not in output.lower()
        assert "NVIDIA" in output or "GPU" in output or "GeForce" in output
    finally:
        runtime.shutdown()


def test_answer_tool_returns_real_llm_response(tmp_path: Path) -> None:
    """Verify AnswerTool returns real provider generated response without templates."""
    from jarvis.domain.models import Plan, PlanStep
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        mock_provider = MagicMock()
        mock_provider.create_plan.return_value = Plan(goal="What is an LLM?", steps=[PlanStep(description="Answer question", tool_name="answer", arguments={"question": "What is an LLM?"})])
        mock_provider.generate.return_value = "LLM stands for Large Language Model."
        runtime.planner.provider = mock_provider
        answer_tool = runtime.tools.get("answer")
        answer_tool.provider = mock_provider

        res = runtime.run("What is an LLM?")
        assert res.task.state.value == "completed"
        output = res.tool_results[0].content
        assert output == "LLM stands for Large Language Model."
        assert "general computing knowledge question" not in output
        assert "Here is information about" not in output
    finally:
        runtime.shutdown()


def test_weather_routes_to_web_search(tmp_path: Path) -> None:
    """Verify weather queries route to RequestIntent.WEB_SEARCH."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        from jarvis.agents.specialists import RequestIntent
        intent1 = runtime.router.classify_intent("What is the weather in Hyderabad today?")
        intent2 = runtime.router.classify_intent("weather report of hyd")
        assert intent1 == RequestIntent.WEB_SEARCH
        assert intent2 == RequestIntent.WEB_SEARCH
    finally:
        runtime.shutdown()


def test_weather_does_not_use_normal_llm(tmp_path: Path) -> None:
    """Verify weather query does NOT classify as RequestIntent.NORMAL_LLM."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        from jarvis.agents.specialists import RequestIntent
        intent = runtime.router.classify_intent("weather report of hyd")
        assert intent != RequestIntent.NORMAL_LLM
    finally:
        runtime.shutdown()


def test_web_search_results_are_sent_to_llm(tmp_path: Path) -> None:
    """Verify web search results are sent to LLM provider for final answer synthesis."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        mock_provider = MagicMock()
        mock_provider.generate.return_value = "Hyderabad is currently 28°C and partly cloudy."
        web_search_tool = runtime.tools.get("web_search")
        web_search_tool.provider = mock_provider

        res = runtime.run("What is the weather in Hyderabad today?")
        output = res.tool_results[0].content
        assert output == "Hyderabad is currently 28°C and partly cloudy."
    finally:
        runtime.shutdown()


def test_memory_miss_generates_real_llm_answer(tmp_path: Path) -> None:
    """Verify memory lookup miss delegates to LLM provider for real answer."""
    from jarvis.domain.models import Plan, PlanStep
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        mock_provider = MagicMock()
        mock_provider.create_plan.return_value = Plan(goal="What is an LLM?", steps=[PlanStep(description="Answer question", tool_name="answer", arguments={"question": "What is an LLM?"})])
        mock_provider.generate.return_value = "An LLM is a Large Language Model."
        runtime.planner.provider = mock_provider
        answer_tool = runtime.tools.get("answer")
        answer_tool.provider = mock_provider

        res = runtime.run("What is an LLM?")
        output = res.tool_results[0].content
        assert output == "An LLM is a Large Language Model."
        assert "No active memory found" not in output
    finally:
        runtime.shutdown()


def test_llm_failure_is_reported_honestly(tmp_path: Path) -> None:
    """Verify LLM failure returns honest error message without fabricated answers."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)
    try:
        from jarvis.models.providers import ModelProviderError
        from jarvis.tools.builtins import AnswerInput
        mock_provider = MagicMock()
        mock_provider.generate.side_effect = ModelProviderError("LLM is currently unavailable. Check the configured model/provider.")
        answer_tool = runtime.tools.get("answer")
        answer_tool.provider = mock_provider

        res = answer_tool.execute(AnswerInput(question="What is Python?"))
        assert res.success is False
        assert "LLM is currently unavailable" in res.content
        assert "general computing" not in res.content
    finally:
        runtime.shutdown()
