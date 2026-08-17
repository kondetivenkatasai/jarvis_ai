from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from jarvis.application.factory import create_runtime
from jarvis.config import Settings
from jarvis.domain.events import EventType
from jarvis.voice.controller import VoiceController, filter_voice_response
from jarvis.voice.health import check_voice_health, print_voice_health_report
from jarvis.voice.stt import (
    LocalSpeechToTextProvider,
    MockSpeechToTextProvider,
)
from jarvis.voice.tts import (
    LocalTextToSpeechProvider,
    MockTextToSpeechProvider,
)
from jarvis.voice.vad import VoiceActivityDetector


def test_stt_provider_interface() -> None:
    mock_stt = MockSpeechToTextProvider(["Hello Jarvis"])
    audio = mock_stt.listen()
    assert audio == b"Hello Jarvis"
    text = mock_stt.transcribe(audio)
    assert text == "Hello Jarvis"
    mock_stt.stop()
    assert mock_stt.listening is False


def test_local_stt_provider_fallback() -> None:
    local_stt = LocalSpeechToTextProvider(language="en-US")
    with patch("speech_recognition.Recognizer.recognize_google", return_value="Open YouTube."):
        text = local_stt.transcribe(b"\x00" * 1000)
        assert text == "Open YouTube."
    local_stt.stop()


def test_tts_provider_interface() -> None:
    mock_tts = MockTextToSpeechProvider()
    assert mock_tts.is_speaking() is False
    mock_tts.speak("Hello world")
    assert "Hello world" in mock_tts.spoken_history
    assert mock_tts.is_speaking() is False
    mock_tts.stop()


def test_local_tts_provider() -> None:
    local_tts = LocalTextToSpeechProvider(volume=0.5)
    assert local_tts.is_speaking() is False
    local_tts.stop()


def test_vad_silence_detection() -> None:
    vad = VoiceActivityDetector(max_record_seconds=10.0, min_speech_seconds=0.2)
    assert vad.max_record_seconds == 10.0
    audio_short = b"\x00" * 100
    res_short = vad.evaluate_audio(audio_short)
    assert res_short["has_min_speech"] is False

    audio_valid = b"\x00" * (16000 * 2)  # 1 second
    res_valid = vad.evaluate_audio(audio_valid)
    assert res_valid["has_min_speech"] is True
    assert res_valid["valid"] is True


def test_voice_response_filter() -> None:
    res1 = filter_voice_response("pytest exited with exit_code=0 stdout=91 passed in 10s")
    assert isinstance(res1, str)

    mock_result = MagicMock()
    mock_task = MagicMock()
    mock_task.state.value = "completed"
    mock_task.summary = "Ran tests: 91 passed in 10s"
    mock_task.error = None
    mock_result.task = mock_task

    res2 = filter_voice_response(mock_result)
    assert res2 == "All 91 tests passed."


def test_voice_controller_single_shot(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", stt_provider="mock", tts_provider="mock")
    runtime = create_runtime(settings)

    mock_stt = MockSpeechToTextProvider(["Check my Python version."])
    mock_tts = MockTextToSpeechProvider()

    controller = VoiceController(runtime, settings, stt=mock_stt, tts=mock_tts)
    result = controller.run_once()

    assert result is not None
    assert len(mock_tts.spoken_history) > 0


def test_voice_command_routing_browser(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True, stt_provider="mock", tts_provider="mock")
    runtime = create_runtime(settings)

    mock_stt = MockSpeechToTextProvider(["Open https://example.com."])
    mock_tts = MockTextToSpeechProvider()

    controller = VoiceController(runtime, settings, stt=mock_stt, tts=mock_tts)

    with patch.object(runtime, "run") as mock_run:
        mock_run_result = MagicMock()
        mock_run_result.task.id = "task-browser-123"
        mock_run_result.task.state.value = "completed"
        mock_run_result.task.summary = "Navigated to https://example.com."
        mock_run.return_value = mock_run_result

        result = controller.run_once()
        assert result == mock_run_result
        mock_run.assert_called_once_with("Open https://example.com.")
        assert any("Navigated to" in text for text in mock_tts.spoken_history)


def test_voice_security_confirmation(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", stt_provider="mock", tts_provider="mock")
    runtime = create_runtime(settings)

    # 1. Test affirmative confirmation ("yes")
    mock_stt_yes = MockSpeechToTextProvider(["yes"])
    mock_tts = MockTextToSpeechProvider()
    controller_yes = VoiceController(runtime, settings, stt=mock_stt_yes, tts=mock_tts)
    assert controller_yes.voice_confirm("Allow command?") is True

    # 2. Test negative confirmation ("no")
    mock_stt_no = MockSpeechToTextProvider(["no"])
    controller_no = VoiceController(runtime, settings, stt=mock_stt_no, tts=mock_tts)
    assert controller_no.voice_confirm("Allow command?") is False

    # 3. Test ambiguous confirmation ("maybe")
    mock_stt_maybe = MockSpeechToTextProvider(["maybe"])
    controller_maybe = VoiceController(runtime, settings, stt=mock_stt_maybe, tts=mock_tts)
    assert controller_maybe.voice_confirm("Allow command?") is False
    assert "Please say yes or no." in mock_tts.spoken_history


def test_voice_task_cancellation(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", stt_provider="mock", tts_provider="mock")
    runtime = create_runtime(settings)

    mock_stt = MockSpeechToTextProvider(["Jarvis, stop"])
    mock_tts = MockTextToSpeechProvider()

    controller = VoiceController(runtime, settings, stt=mock_stt, tts=mock_tts)
    controller.active_task_id = "task-123"

    with patch.object(runtime, "cancel_task", return_value=True) as mock_cancel:
        controller.process_voice_command("Jarvis, stop")
        mock_cancel.assert_called_once_with("task-123")
        assert "Task cancelled." in mock_tts.spoken_history


def test_tts_interruption(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", stt_provider="mock", tts_provider="mock")
    runtime = create_runtime(settings)
    mock_tts = MockTextToSpeechProvider()

    controller = VoiceController(runtime, settings, tts=mock_tts)
    controller.stop_speaking()
    assert mock_tts.is_speaking() is False


def test_voice_health_checks(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    health = check_voice_health(settings)

    assert health["microphone"] == "OK"
    assert health["stt"] == "OK"
    assert health["tts"] == "OK"
    assert print_voice_health_report(settings) is True


def test_voice_events_published(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", stt_provider="mock", tts_provider="mock")
    runtime = create_runtime(settings)

    published_events = []
    runtime.events.subscribe(lambda e: published_events.append(e.type))

    mock_stt = MockSpeechToTextProvider(["Check my Python version."])
    mock_tts = MockTextToSpeechProvider()

    controller = VoiceController(runtime, settings, stt=mock_stt, tts=mock_tts)
    controller.run_once()

    assert EventType.VOICE_SESSION_STARTED in published_events
    assert EventType.VOICE_LISTENING_STARTED in published_events
    assert EventType.VOICE_COMMAND_RECEIVED in published_events
    assert EventType.VOICE_TTS_STARTED in published_events
    assert EventType.VOICE_SESSION_STOPPED in published_events


def test_voice_diagnostics(tmp_path: Path) -> None:
    from jarvis.voice.health import diagnose_voice_pipeline
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", stt_provider="mock", tts_provider="mock")
    diag = diagnose_voice_pipeline(settings)

    assert "capture_ok" in diag
    assert "rms" in diag
    assert "speech_detected" in diag
    assert "stt_ready" in diag


def test_incomplete_voice_command_guard(tmp_path: Path) -> None:
    from jarvis.voice.controller import is_incomplete_command
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", stt_provider="mock", tts_provider="mock")
    runtime = create_runtime(settings)

    assert is_incomplete_command("Jarvis, open YouTube and") is True
    assert is_incomplete_command("open Chrome then") is True
    assert is_incomplete_command("search for") is True
    assert is_incomplete_command("Open YouTube and search for React tutorials") is False
    assert is_incomplete_command("Open YouTube") is False

    mock_stt = MockSpeechToTextProvider(["Open YouTube and"])
    mock_tts = MockTextToSpeechProvider()

    controller = VoiceController(runtime, settings, stt=mock_stt, tts=mock_tts)
    result = controller.run_once()

    assert result is None
    assert "Please finish your command." in mock_tts.spoken_history


def test_vad_utterance_evaluation() -> None:
    vad = VoiceActivityDetector(max_record_seconds=15.0, silence_seconds=1.8, min_speech_seconds=0.3)
    audio = b"\x00" * (16000 * 2)  # 1s audio
    res = vad.evaluate_utterance(audio, speech_start_time=100.0, silence_duration=1.8, finalized_reason="sustained_silence")

    assert res["duration_seconds"] == 1.0
    assert res["speech_detected"] is True
    assert res["silence_duration"] == 1.8
    assert res["utterance_finalized_reason"] == "sustained_silence"
    assert res["valid"] is True
