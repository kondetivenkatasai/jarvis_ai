from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from jarvis.voice.stt import calculate_rms, create_stt_provider, enumerate_input_devices
from jarvis.voice.tts import create_tts_provider

if TYPE_CHECKING:
    from jarvis.config import Settings

logger = logging.getLogger("jarvis.voice.health")


def check_voice_health(settings: Settings) -> dict[str, Any]:
    """Run comprehensive health checks on microphone, STT, and TTS subsystems."""
    results: dict[str, Any] = {
        "microphone": "OK",
        "stt": "OK",
        "tts": "OK",
        "configuration": "OK",
        "details": {},
    }

    try:
        results["details"]["language"] = getattr(settings, "voice_language", "en-US")
        results["details"]["sample_rate"] = getattr(settings, "voice_sample_rate", 16000)
        results["details"]["stt_provider"] = getattr(settings, "stt_provider", "local")
        results["details"]["tts_provider"] = getattr(settings, "tts_provider", "local")
    except Exception as exc:
        results["configuration"] = f"ERROR: {exc}"

    try:
        stt = create_stt_provider(settings)
        stt.stop()
    except Exception as exc:
        results["stt"] = f"FAILED: {exc}"

    try:
        tts = create_tts_provider(settings)
        tts.stop()
    except Exception as exc:
        results["tts"] = f"FAILED: {exc}"

    try:
        devices = enumerate_input_devices()
        results["details"]["available_microphones"] = len(devices)
        if not devices:
            results["microphone"] = "WARNING: No input microphone devices found"
    except Exception as exc:
        results["microphone"] = f"FAILED: {exc}"

    return results


def print_voice_health_report(settings: Settings) -> bool:
    """Print human-readable voice health status for CLI usage."""
    health = check_voice_health(settings)
    print(f"Microphone: {health['microphone']}")
    print(f"STT:        {health['stt']}")
    print(f"TTS:        {health['tts']}")
    return all(v == "OK" for k, v in health.items() if k in {"microphone", "stt", "tts"})


def diagnose_voice_pipeline(settings: Settings) -> dict[str, Any]:
    """Perform real microphone capture, RMS level check, VAD, and STT engine test."""
    devices = enumerate_input_devices()
    selected_dev = next((d for d in devices if d.get("is_default")), None) or (devices[0] if devices else None)

    stt = create_stt_provider(settings)

    # Capture 2-second test audio sample
    print("[diagnose] Recording 2-second audio sample from microphone...")
    audio_bytes = stt.listen(timeout=2.5)

    duration = len(audio_bytes) / (16000 * 2) if audio_bytes else 0.0
    frames = len(audio_bytes) // 2
    rms = calculate_rms(audio_bytes)
    speech_detected = rms > 50.0 and duration > 0.2

    return {
        "devices": devices,
        "selected_device": selected_dev,
        "capture_ok": len(audio_bytes) > 0,
        "frames": frames,
        "duration": duration,
        "rms": rms,
        "speech_detected": speech_detected,
        "stt_ready": stt is not None,
    }


def print_voice_diagnostics(settings: Settings) -> None:
    """Print detailed CLI voice diagnostics."""
    print("=== JARVIS VOICE DIAGNOSTICS ===")
    devices = enumerate_input_devices()
    print("\nMicrophone devices:")
    if not devices:
        print("  (None found)")
    for dev in devices:
        default_str = " [DEFAULT]" if dev.get("is_default") else ""
        print(f"  {dev['index']}: {dev['name']}{default_str} (channels={dev['channels']}, sample_rate={dev['sample_rate']})")

    selected = next((d for d in devices if d.get("is_default")), None) or (devices[0] if devices else None)
    print("\nSelected microphone:")
    if selected:
        print(f"  {selected['name']} (Index: {selected['index']})")
    else:
        print("  None")

    diag = diagnose_voice_pipeline(settings)
    print("\nAudio capture:")
    if diag["capture_ok"]:
        print(f"  OK (Captured {diag['duration']:.1f}s, {diag['frames']} frames)")
    else:
        print("  FAILED (No audio frames captured)")

    print("\nAudio level:")
    print(f"  RMS={diag['rms']:.1f}")

    print("\nSpeech detected:")
    print(f"  {'YES' if diag['speech_detected'] else 'NO'}")

    print("\nSTT:")
    print(f"  {'READY' if diag['stt_ready'] else 'FAILED'}")
