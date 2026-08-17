from __future__ import annotations

import logging
import math
import struct
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from jarvis.config import Settings

logger = logging.getLogger("jarvis.voice.stt")


def calculate_rms(pcm_data: bytes, sample_width: int = 2) -> float:
    """Calculate Root Mean Square (RMS) energy volume level of PCM audio frames."""
    if not pcm_data:
        return 0.0
    count = len(pcm_data) // sample_width
    if count == 0:
        return 0.0
    format_str = f"<{count}h" if sample_width == 2 else f"<{count}b"
    try:
        samples = struct.unpack(format_str, pcm_data[: count * sample_width])
        sum_squares = sum(float(sample) ** 2 for sample in samples)
        return math.sqrt(sum_squares / count)
    except Exception:
        return 0.0


def enumerate_input_devices() -> list[dict[str, Any]]:
    """Enumerate all system microphone input devices."""
    devices: list[dict[str, Any]] = []
    try:
        import sounddevice as sd  # type: ignore[import-untyped]

        all_devs = sd.query_devices()
        default_in = sd.default.device[0] if isinstance(sd.default.device, (list, tuple)) else sd.default.device
        for idx, dev in enumerate(all_devs):
            if dev.get("max_input_channels", 0) > 0:
                devices.append(
                    {
                        "index": idx,
                        "name": dev.get("name", f"Device {idx}"),
                        "channels": dev.get("max_input_channels", 1),
                        "sample_rate": int(dev.get("default_samplerate", 16000)),
                        "is_default": idx == default_in,
                    }
                )
    except Exception as exc:
        logger.warning("SOUNDDEVICE_ENUMERATION_FAILED: %s", exc)

    if not devices:
        try:
            import pyaudio  # type: ignore[import-untyped]

            pa = pyaudio.PyAudio()
            default_idx = -1
            try:
                default_idx = pa.get_default_input_device_info().get("index", -1)
            except Exception:
                pass

            for i in range(pa.get_device_count()):
                info = pa.get_device_info_by_index(i)
                if info.get("maxInputChannels", 0) > 0:
                    devices.append(
                        {
                            "index": i,
                            "name": info.get("name", f"Device {i}"),
                            "channels": info.get("maxInputChannels", 1),
                            "sample_rate": int(info.get("defaultSampleRate", 16000)),
                            "is_default": i == default_idx,
                        }
                    )
            pa.terminate()
        except Exception as exc:
            logger.warning("PYAUDIO_ENUMERATION_FAILED: %s", exc)

    return devices


class SpeechToTextProvider(ABC):
    """Abstract provider interface for speech recognition (STT)."""

    last_metadata: dict[str, Any] = {}

    @abstractmethod
    def listen(self, timeout: float | None = None) -> bytes:
        """Capture raw audio data from microphone input."""

    @abstractmethod
    def transcribe(self, audio_data: bytes) -> str:
        """Transcribe captured raw audio data into text."""

    @abstractmethod
    def stop(self) -> None:
        """Stop listening and release underlying audio resources."""


class MockSpeechToTextProvider(SpeechToTextProvider):
    """Deterministic STT provider for testing and offline simulation."""

    def __init__(self, responses: list[str] | None = None) -> None:
        self.responses = list(responses or ["Open YouTube."])
        self._index = 0
        self.listening = False
        self.last_metadata = {
            "device_name": "Mock Microphone",
            "device_index": 0,
            "sample_rate": 16000,
            "channels": 1,
            "audio_frames": 16000,
            "recording_duration": 1.0,
            "rms_volume_level": 500.0,
            "speech_detected": True,
            "audio_buffer_sent": True,
            "transcription_result": "",
            "failure_reason": None,
        }

    def listen(self, timeout: float | None = None) -> bytes:
        self.listening = True
        if self._index < len(self.responses):
            text = self.responses[self._index]
            self._index += 1
        else:
            text = ""
        self.listening = False
        self.last_metadata["transcription_result"] = text
        return text.encode("utf-8")

    def transcribe(self, audio_data: bytes) -> str:
        res = audio_data.decode("utf-8", errors="ignore")
        self.last_metadata["transcription_result"] = res
        return res

    def stop(self) -> None:
        self.listening = False


class LocalSpeechToTextProvider(SpeechToTextProvider):
    """Local Speech-to-Text provider capturing real microphone input."""

    def __init__(
        self,
        language: str = "en-US",
        sample_rate: int = 16000,
        device_index: int | None = None,
        energy_threshold: float = 150.0,
        silence_seconds: float = 1.8,
    ) -> None:
        self.language = language
        self.sample_rate = sample_rate
        self.device_index = device_index
        self.energy_threshold = energy_threshold
        self.silence_seconds = silence_seconds
        self._listening = False
        self._raw_sr_audio: Any | None = None
        self.last_metadata = {}

    def listen(self, timeout: float | None = 15.0) -> bytes:
        import time

        self._listening = True
        self.last_metadata = {}
        self._raw_sr_audio = None
        timeout_val = timeout or 15.0

        devices = enumerate_input_devices()
        selected_device = None
        if self.device_index is not None:
            selected_device = next((d for d in devices if d["index"] == self.device_index), None)
        if not selected_device:
            selected_device = next((d for d in devices if d.get("is_default")), None) or (devices[0] if devices else None)

        device_name = selected_device["name"] if selected_device else "Default Microphone"
        device_idx = selected_device["index"] if selected_device else None
        channels = selected_device["channels"] if selected_device else 1

        logger.info(
            "LOCAL_STT_LISTENING device_name='%s' device_index=%s available_devices=%d sample_rate=%d channels=%d timeout=%.1f pause_threshold=%.1f",
            device_name,
            device_idx,
            len(devices),
            self.sample_rate,
            channels,
            timeout_val,
            self.silence_seconds,
        )

        recorded_bytes = b""
        duration = 0.0
        rms_level = 0.0
        speech_start_time: float | None = None
        finalized_reason = "sustained_silence"

        try:
            import speech_recognition as sr  # type: ignore[import-untyped]

            r = sr.Recognizer()
            r.energy_threshold = self.energy_threshold
            r.dynamic_energy_threshold = True
            r.pause_threshold = self.silence_seconds
            r.non_speaking_duration = 0.8
            r.phrase_threshold = 0.3

            with sr.Microphone(device_index=device_idx, sample_rate=self.sample_rate) as source:
                r.adjust_for_ambient_noise(source, duration=0.4)
                logger.info(
                    "AMBIENT_NOISE_ADJUSTED energy_threshold=%.1f pause_threshold=%.1fs non_speaking_duration=%.1fs",
                    r.energy_threshold,
                    r.pause_threshold,
                    r.non_speaking_duration,
                )
                capture_start = time.time()
                try:
                    sr_audio = r.listen(source, timeout=timeout_val, phrase_time_limit=timeout_val)
                    speech_start_time = capture_start
                    recorded_bytes = sr_audio.get_raw_data()
                    duration = len(recorded_bytes) / (self.sample_rate * 2) if self.sample_rate > 0 else 0.0
                    rms_level = calculate_rms(recorded_bytes)
                    self._raw_sr_audio = sr_audio
                    finalized_reason = "sustained_silence" if duration < timeout_val else "max_duration_timeout"
                except sr.WaitTimeoutError:
                    finalized_reason = "no_speech_timeout"
                    logger.info("RECORDING_TIMED_OUT no speech detected within timeout=%.1f", timeout_val)
        except Exception as exc:
            logger.warning("SPEECH_RECOGNITION_CAPTURE_FALLBACK: %s", exc)
            try:
                import sounddevice as sd

                duration_target = min(timeout_val, 5.0)
                rec = sd.rec(int(duration_target * self.sample_rate), samplerate=self.sample_rate, channels=1, dtype="int16", device=device_idx)
                sd.wait()
                recorded_bytes = rec.tobytes()
                duration = duration_target
                rms_level = calculate_rms(recorded_bytes)
                finalized_reason = "fallback_stream"
            except Exception as sd_exc:
                logger.error("SOUNDDEVICE_CAPTURE_FAILED: %s", sd_exc)

        frame_count = len(recorded_bytes) // 2
        speech_detected = rms_level > 50.0 and duration > 0.2

        self.last_metadata = {
            "device_name": device_name,
            "available_devices": [d["name"] for d in devices],
            "device_index": device_idx,
            "sample_rate": self.sample_rate,
            "channels": channels,
            "audio_frames": frame_count,
            "frames_captured": frame_count,
            "recording_duration": duration,
            "speech_duration": duration,
            "silence_duration": self.silence_seconds if speech_detected else 0.0,
            "speech_start_time": speech_start_time,
            "rms_volume_level": rms_level,
            "speech_detected": speech_detected,
            "utterance_finalized_reason": finalized_reason,
            "audio_buffer_sent": len(recorded_bytes) > 0,
            "transcription_result": "",
            "failure_reason": None if len(recorded_bytes) > 0 else f"Silence / No audio recorded ({finalized_reason})",
        }

        logger.info(
            "AUDIO_CAPTURE_COMPLETED frames=%d duration=%.2fs rms=%.1f speech_detected=%s reason=%s buffer_sent=%s",
            frame_count,
            duration,
            rms_level,
            speech_detected,
            finalized_reason,
            len(recorded_bytes) > 0,
        )

        return recorded_bytes

    def transcribe(self, audio_data: bytes) -> str:
        if not audio_data:
            self.last_metadata["transcription_result"] = ""
            if not self.last_metadata.get("failure_reason"):
                self.last_metadata["failure_reason"] = "No audio buffer captured (silence or microphone timeout)"
            logger.info("STT_TRANSCRIBE_UNSUCCESSFUL reason='%s'", self.last_metadata["failure_reason"])
            return ""

        try:
            import speech_recognition as sr

            r = sr.Recognizer()
            if self._raw_sr_audio is not None:
                audio_obj = self._raw_sr_audio
            else:
                audio_obj = sr.AudioData(audio_data, self.sample_rate, 2)

            try:
                text = r.recognize_google(audio_obj, language=self.language).strip()
                if not text and self.language != "te-IN":
                    try:
                        text = r.recognize_google(audio_obj, language="te-IN").strip()
                    except Exception:
                        pass
                self.last_metadata["transcription_result"] = text
                self.last_metadata["failure_reason"] = None if text else "Audio unrecognised / speech indistinct"
                logger.info("STT_TRANSCRIBE_SUCCESS result='%s'", text)
                return text
            except sr.UnknownValueError:
                if self.language != "te-IN":
                    try:
                        text = r.recognize_google(audio_obj, language="te-IN").strip()
                        if text:
                            self.last_metadata["transcription_result"] = text
                            self.last_metadata["failure_reason"] = None
                            logger.info("STT_TRANSCRIBE_SUCCESS_TELUGU result='%s'", text)
                            return text
                    except Exception:
                        pass
                self.last_metadata["transcription_result"] = ""
                self.last_metadata["failure_reason"] = "Audio unrecognised / speech indistinct"
                logger.info("STT_TRANSCRIBE_UNSUCCESSFUL reason='%s'", self.last_metadata["failure_reason"])
                return ""
            except sr.RequestError as req_err:
                self.last_metadata["transcription_result"] = ""
                self.last_metadata["failure_reason"] = f"STT recognition service error: {req_err}"
                logger.warning("STT_TRANSCRIBE_REQUEST_ERROR: %s", req_err)
                return ""
        except ImportError as imp_err:
            self.last_metadata["transcription_result"] = ""
            self.last_metadata["failure_reason"] = f"Missing SpeechRecognition dependency: {imp_err}"
            logger.error("STT_DEPENDENCY_MISSING: %s", imp_err)
            return ""
        except Exception as exc:
            self.last_metadata["transcription_result"] = ""
            self.last_metadata["failure_reason"] = f"STT error: {exc}"
            logger.error("STT_TRANSCRIBE_EXCEPTION: %s", exc)
            return ""

    def stop(self) -> None:
        self._listening = False


def create_stt_provider(settings: Settings) -> SpeechToTextProvider:
    provider_type = getattr(settings, "stt_provider", "local").lower()
    if provider_type == "mock":
        return MockSpeechToTextProvider()
    return LocalSpeechToTextProvider(
        language=getattr(settings, "voice_language", "en-US"),
        sample_rate=getattr(settings, "voice_sample_rate", 16000),
        silence_seconds=getattr(settings, "voice_silence_seconds", 1.8),
    )
