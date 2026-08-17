from __future__ import annotations

import array
import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from jarvis.config import Settings

logger = logging.getLogger("jarvis.voice.vad")


class VoiceActivityDetector:
    """Detects speech onset, trailing silence cutoffs, pre-buffers, and noise thresholds."""

    def __init__(
        self,
        max_record_seconds: float = 15.0,
        silence_seconds: float = 1.8,
        min_speech_seconds: float = 0.3,
        sample_rate: int = 16000,
        energy_threshold: float = 300.0,
    ) -> None:
        self.max_record_seconds = max_record_seconds
        self.silence_seconds = silence_seconds
        self.min_speech_seconds = min_speech_seconds
        self.sample_rate = sample_rate
        self.energy_threshold = energy_threshold

    def is_speech_chunk(self, chunk: bytes, energy_threshold: float | None = None) -> bool:
        if not chunk:
            return False
        thresh = energy_threshold if energy_threshold is not None else self.energy_threshold
        try:
            samples = array.array("h", chunk)
            if not samples:
                return False
            energy = sum(abs(s) for s in samples) / len(samples)
            return energy > thresh
        except Exception:
            return len(chunk) > 100

    def evaluate_audio(self, audio_data: bytes) -> dict[str, float | bool]:
        length_seconds = len(audio_data) / (self.sample_rate * 2) if self.sample_rate > 0 else 0.0
        has_min_speech = length_seconds >= self.min_speech_seconds
        exceeds_max = length_seconds >= self.max_record_seconds
        return {
            "duration_seconds": length_seconds,
            "has_min_speech": has_min_speech,
            "exceeds_max": exceeds_max,
            "valid": has_min_speech and not exceeds_max,
        }

    def evaluate_utterance(
        self,
        audio_data: bytes,
        speech_start_time: float | None = None,
        silence_duration: float = 0.0,
        finalized_reason: str = "sustained_silence",
    ) -> dict[str, Any]:
        length_seconds = len(audio_data) / (self.sample_rate * 2) if self.sample_rate > 0 else 0.0
        speech_detected = length_seconds >= self.min_speech_seconds
        return {
            "duration_seconds": length_seconds,
            "speech_detected": speech_detected,
            "speech_start_time": speech_start_time,
            "silence_duration": silence_duration,
            "utterance_finalized_reason": finalized_reason,
            "valid": speech_detected and length_seconds <= self.max_record_seconds,
        }


def create_vad(settings: Settings) -> VoiceActivityDetector:
    return VoiceActivityDetector(
        max_record_seconds=getattr(settings, "voice_max_record_seconds", 15.0),
        silence_seconds=getattr(settings, "voice_silence_seconds", 1.8),
        min_speech_seconds=getattr(settings, "voice_min_speech_seconds", 0.3),
        sample_rate=getattr(settings, "voice_sample_rate", 16000),
    )
