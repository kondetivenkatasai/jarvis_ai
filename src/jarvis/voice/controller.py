from __future__ import annotations

import logging
import re
import time
from typing import TYPE_CHECKING, Any

from jarvis.domain.events import Event, EventType
from jarvis.voice.stt import SpeechToTextProvider, create_stt_provider
from jarvis.voice.tts import TextToSpeechProvider, create_tts_provider
from jarvis.voice.vad import VoiceActivityDetector, create_vad

if TYPE_CHECKING:
    from jarvis.agents.runtime import AgentRuntime
    from jarvis.config import Settings
    from jarvis.domain.models import ExecutionResult

logger = logging.getLogger("jarvis.voice.controller")

APPROVAL_KEYWORDS = {"yes", "allow", "continue", "yep", "sure", "ok", "okay", "proceed"}
DENIAL_KEYWORDS = {"no", "deny", "cancel", "stop", "dont", "don't", "halt"}


def filter_voice_response(result: Any) -> str:
    """Filter raw execution results into concise, human-friendly spoken text."""
    if result is None:
        return "Command completed."

    task = getattr(result, "task", None)
    if task:
        state_str = task.state.value if hasattr(task.state, "value") else str(task.state)
        summary = task.summary or ""
        error = task.error or ""

        if state_str == "completed":
            if summary:
                clean = re.sub(r"```[\s\S]*?```", "", summary).strip()
                clean = re.sub(r"\s+", " ", clean)
                # Parse common test results
                pytest_match = re.search(r"(\d+)\s+passed", clean)
                if pytest_match:
                    return f"All {pytest_match.group(1)} tests passed."
                if len(clean) > 120:
                    return clean[:120].rstrip() + "..."
                return clean or "Task completed successfully."
            return "Task completed."
        if state_str in {"cancelled", "paused"}:
            return f"Task was {state_str}."
        if error:
            clean_err = error.split("\n")[0][:100]
            return f"Task failed: {clean_err}"
        return "Task finished with errors."

    text = str(result)
    text = re.sub(r"```[\s\S]*?```", "", text).strip()
    text = re.sub(r"\s+", " ", text)
    if len(text) > 120:
        return text[:120].rstrip() + "..."
    return text or "Done."


INCOMPLETE_TRAILING_WORDS = {"and", "then", "but", "or", "to", "for", "with", "about", "in", "by", "if", "so"}


def is_incomplete_command(text: str) -> bool:
    """Check if command ends with an incomplete trailing conjunction or preposition."""
    if not text:
        return False
    words = re.findall(r"\b\w+\b", text.lower())
    if not words:
        return False
    return words[-1] in INCOMPLETE_TRAILING_WORDS


class VoiceController:
    """Manages push-to-talk voice interactions, VAD, STT, Runtime routing, and TTS."""

    def __init__(
        self,
        runtime: AgentRuntime,
        settings: Settings,
        stt: SpeechToTextProvider | None = None,
        tts: TextToSpeechProvider | None = None,
        vad: VoiceActivityDetector | None = None,
    ) -> None:
        self.runtime = runtime
        self.settings = settings
        self.stt = stt or create_stt_provider(settings)
        self.tts = tts or create_tts_provider(settings)
        self.vad = vad or create_vad(settings)
        self.active_session = False
        self.active_task_id: str | None = None
        self.state: str = "READY"

    def set_state(self, state: str) -> None:
        self.state = state
        logger.info("VOICE_STATE_CHANGED state=%s", state)
        if self.runtime and hasattr(self.runtime, "events") and self.runtime.events:
            evt_type = EventType.VOICE_SESSION_STARTED
            if state == "LISTENING":
                evt_type = EventType.VOICE_LISTENING_STARTED
            elif state == "TRANSCRIBING":
                evt_type = EventType.VOICE_TRANSCRIPTION_STARTED
            elif state == "SPEAKING":
                evt_type = EventType.VOICE_TTS_STARTED

            self.runtime.events.publish(Event(type=evt_type, task_id="voice", payload={"state": state}))

    def voice_confirm(self, prompt: str) -> bool:
        """Handle voice confirmation prompt with approval safety."""
        self.speak(prompt)
        print(f"[voice prompt] {prompt}")
        print("[voice] Awaiting confirmation (say yes or no)...")

        audio_data = self.stt.listen(timeout=5.0)
        raw_text = self.stt.transcribe(audio_data).strip().lower()
        print(f"[voice] Received confirmation input: '{raw_text}'")

        if any(word in raw_text for word in APPROVAL_KEYWORDS):
            return True
        if any(word in raw_text for word in DENIAL_KEYWORDS):
            return False

        # Low confidence / ambiguous speech safety prompt
        self.speak("Please say yes or no.")
        print("[voice] Ambiguous input. Please say yes or no.")
        return False

    def speak(self, text: str) -> None:
        """Speak text response while publishing TTS events."""
        if not text:
            return
        self.set_state("SPEAKING")
        if self.runtime.events:
            self.runtime.events.publish(Event(type=EventType.VOICE_TTS_STARTED, task_id=self.active_task_id or "voice", payload={"text": text}))

        self.tts.speak(text)

        if self.runtime.events:
            self.runtime.events.publish(Event(type=EventType.VOICE_TTS_COMPLETED, task_id=self.active_task_id or "voice", payload={"text": text}))
        self.set_state("READY")

    def stop_speaking(self) -> None:
        """Stop TTS audio output immediately."""
        self.tts.stop()
        self.set_state("READY")

    def process_voice_command(self, command_text: str) -> ExecutionResult | None:
        """Route transcribed command_text to AgentRuntime and speak filtered result."""
        clean_text = command_text.strip()
        print(f"[voice] You said: {clean_text}")

        if self.runtime.events:
            self.runtime.events.publish(Event(type=EventType.VOICE_COMMAND_RECEIVED, task_id="voice", payload={"command": clean_text}))

        # Special voice session termination
        if clean_text.lower() in {"exit", "quit", "goodbye", "exit voice", "stop voice"}:
            self.speak("Goodbye.")
            self.active_session = False
            self.set_state("READY")
            return None

        # Emergency task cancellation override ("Jarvis, stop")
        if any(kw in clean_text.lower() for kw in ("jarvis, stop", "jarvis stop", "stop task", "cancel task")):
            if self.active_task_id:
                self.runtime.cancel_task(self.active_task_id)
                self.speak("Task cancelled.")
                self.set_state("READY")
                return None

        try:
            self.set_state("THINKING")
            time.sleep(0.05)
            self.set_state("EXECUTING")
            result = self.runtime.run(clean_text)
            if result and hasattr(result, "task") and result.task:
                self.active_task_id = str(getattr(result.task, "id", "voice"))

            from jarvis.language.multilingual import MultilingualProcessor
            multilingual = MultilingualProcessor()
            lang = multilingual.detect_language(clean_text)

            spoken_summary = filter_voice_response(result)
            natural_spoken = multilingual.format_response(spoken_summary, lang)
            print(f"[voice response] {natural_spoken}")
            self.speak(natural_spoken)
            return result
        except Exception as exc:
            logger.error("VOICE_COMMAND_EXECUTION_FAILED: %s", exc)
            if self.runtime.events:
                self.runtime.events.publish(Event(type=EventType.VOICE_COMMAND_FAILED, task_id="voice", payload={"error": str(exc)}))
            self.speak("Sorry, something went wrong while processing your command.")
            self.set_state("READY")
            return None

    def run_once(self) -> ExecutionResult | None:
        """Listen for one voice command, process it, speak the result, and exit."""
        self.active_session = True
        if self.runtime.events:
            self.runtime.events.publish(Event(type=EventType.VOICE_SESSION_STARTED, task_id="voice"))

        try:
            self.set_state("LISTENING")
            audio_data = self.stt.listen(timeout=self.settings.voice_max_record_seconds)

            self.set_state("TRANSCRIBING")
            command_text = self.stt.transcribe(audio_data)

            if self.runtime.events:
                self.runtime.events.publish(Event(type=EventType.VOICE_TRANSCRIPTION_COMPLETED, task_id="voice", payload={"text": command_text, "source": "voice"}))

            if not command_text.strip():
                failure_reason = getattr(self.stt, "last_metadata", {}).get("failure_reason")
                if failure_reason:
                    logger.info("VOICE_STT_UNSUCCESSFUL_REASON: %s", failure_reason)
                print("[voice] Sorry, I couldn't understand that.")
                self.speak("Sorry, I couldn't understand that.")
                self.set_state("READY")
                return None

            if is_incomplete_command(command_text):
                logger.info("INCOMPLETE_VOICE_COMMAND_DETECTED text='%s'", command_text)
                print(f"[voice] Incomplete command detected: '{command_text.strip()}'")
                print("[voice] Please finish your command.")
                self.speak("Please finish your command.")
                self.set_state("READY")
                return None

            self.set_state("THINKING")
            return self.process_voice_command(command_text)
        finally:
            self.close()

    def run_loop(self) -> None:
        """Continuous push-to-talk voice loop with low CPU usage."""
        self.active_session = True
        print("[voice] Continuous voice interaction started. Say 'exit' or 'quit' to end.")
        if self.runtime.events:
            self.runtime.events.publish(Event(type=EventType.VOICE_SESSION_STARTED, task_id="voice"))

        try:
            while self.active_session:
                print("\n[voice] Listening...")
                audio_data = self.stt.listen(timeout=self.settings.voice_max_record_seconds)
                command_text = self.stt.transcribe(audio_data).strip()

                if not command_text:
                    time.sleep(0.1)
                    continue

                if command_text.lower() in {"exit", "quit", "exit voice", "quit voice"}:
                    print("[voice] Voice session ended.")
                    self.speak("Goodbye.")
                    break

                if is_incomplete_command(command_text):
                    logger.info("INCOMPLETE_VOICE_COMMAND_DETECTED text='%s'", command_text)
                    print(f"[voice] Incomplete command detected: '{command_text}'")
                    print("[voice] Please finish your command.")
                    self.speak("Please finish your command.")
                    time.sleep(0.1)
                    continue

                self.process_voice_command(command_text)
                time.sleep(0.1)
        finally:
            self.close()

    def close(self) -> None:
        """Release underlying STT, TTS, and VAD audio resources cleanly."""
        self.active_session = False
        try:
            self.stt.stop()
            self.tts.stop()
        except Exception as exc:
            logger.warning("VOICE_CLEANUP_WARNING: %s", exc)
        if self.runtime.events:
            self.runtime.events.publish(Event(type=EventType.VOICE_SESSION_STOPPED, task_id="voice"))
