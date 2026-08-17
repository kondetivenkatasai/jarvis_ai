from __future__ import annotations

import logging
import os
import subprocess
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from jarvis.config import Settings

logger = logging.getLogger("jarvis.voice.tts")


class TextToSpeechProvider(ABC):
    """Abstract provider interface for text-to-speech synthesis (TTS)."""

    @abstractmethod
    def speak(self, text: str) -> None:
        """Synthesize and speak text output."""

    @abstractmethod
    def stop(self) -> None:
        """Immediately stop active speech playback."""

    @abstractmethod
    def is_speaking(self) -> bool:
        """Check whether the provider is currently playing audio."""


class MockTextToSpeechProvider(TextToSpeechProvider):
    """Deterministic TTS provider for testing and offline simulation."""

    def __init__(self) -> None:
        self.spoken_history: list[str] = []
        self._is_speaking = False

    def speak(self, text: str) -> None:
        if not text:
            return
        self._is_speaking = True
        self.spoken_history.append(text)
        logger.info("MOCK_TTS_SPOKE: %s", text)
        self._is_speaking = False

    def stop(self) -> None:
        self._is_speaking = False

    def is_speaking(self) -> bool:
        return self._is_speaking


class LocalTextToSpeechProvider(TextToSpeechProvider):
    """Local Text-to-Speech provider using Windows SAPI or pyttsx3."""

    def __init__(self, volume: float = 1.0) -> None:
        self.volume = volume
        self._speaking = False
        self._process: subprocess.Popen[str] | None = None

    def speak(self, text: str) -> None:
        if not text.strip():
            return
        self._speaking = True
        logger.info("LOCAL_TTS_SPEAKING text=%s", text[:60])
        try:
            if os.name == "nt":
                # Windows PowerShell SAPI fallback
                escaped = text.replace('"', '""').replace("'", "''")
                ps_script = f'Add-Type -AssemblyName System.Speech; $synth = New-Object System.Speech.Synthesis.SpeechSynthesizer; $synth.Volume = [int]({int(self.volume * 100)}); $synth.Speak("{escaped}")'
                self._process = subprocess.Popen(["powershell", "-NoProfile", "-Command", ps_script], text=True)
                self._process.wait(timeout=30)
            else:
                print(f"[Jarvis Voice] {text}")
        except Exception as exc:
            logger.warning("TTS_PLAYBACK_ERROR: %s", exc)
        finally:
            self._speaking = False
            self._process = None

    def stop(self) -> None:
        self._speaking = False
        if self._process is not None:
            try:
                self._process.terminate()
            except Exception:
                pass
            self._process = None

    def is_speaking(self) -> bool:
        return self._speaking


def create_tts_provider(settings: Settings) -> TextToSpeechProvider:
    provider_type = getattr(settings, "tts_provider", "local").lower()
    if provider_type == "mock":
        return MockTextToSpeechProvider()
    return LocalTextToSpeechProvider(volume=getattr(settings, "voice_volume", 1.0))
