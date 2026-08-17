from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from jarvis.domain.events import Event, EventType
from jarvis.ui.desktop.autostart import AutostartManager
from jarvis.ui.desktop.system_monitor import SystemMonitor

if TYPE_CHECKING:
    from jarvis.agents.runtime import AgentRuntime
    from jarvis.voice.controller import VoiceController

logger = logging.getLogger("jarvis.desktop.server")

STATIC_DIR = Path(__file__).parent / "static"


class ChatRequest(BaseModel):
    command: str
    is_voice: bool = False


class SettingsUpdate(BaseModel):
    voice_enabled: bool | None = None
    tts_enabled: bool | None = None
    whisper_enabled: bool | None = None
    mic_enabled: bool | None = None
    speak_responses: bool | None = None
    voice_mode: str | None = None
    autostart_windows: bool | None = None


def create_desktop_app(runtime: AgentRuntime, voice_controller: VoiceController | None = None) -> FastAPI:
    """Create FastAPI application bridge connecting AgentRuntime and VoiceController to Desktop GUI."""
    app = FastAPI(title="Jarvis Desktop AI", version="2.0.0")

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    monitor = SystemMonitor()
    active_websockets: set[WebSocket] = set()

    # Mount static assets
    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # Broadcast event handler
    def _broadcast_event(evt: Event) -> None:
        if not active_websockets:
            return
        payload_data = {
            "type": evt.type.value if hasattr(evt.type, "value") else str(evt.type),
            "task_id": evt.task_id,
            "timestamp": evt.timestamp.isoformat() if hasattr(evt.timestamp, "isoformat") else str(evt.timestamp),
            "payload": evt.payload or {},
        }
        msg_str = json.dumps(payload_data)
        # Broadcast asynchronously
        loop = getattr(app.state, "loop", None)
        if loop and loop.is_running():
            asyncio.run_coroutine_threadsafe(_async_broadcast(msg_str), loop)

    async def _async_broadcast(message: str) -> None:
        disconnected = set()
        for ws in list(active_websockets):
            try:
                await ws.send_text(message)
            except Exception:
                disconnected.add(ws)
        active_websockets.difference_update(disconnected)

    # Register EventBus subscriber
    if runtime.events:
        runtime.events.subscribe(_broadcast_event)

    @app.on_event("startup")
    async def _on_startup() -> None:
        app.state.loop = asyncio.get_running_loop()

    @app.get("/", response_class=HTMLResponse)
    async def index() -> HTMLResponse:
        index_file = STATIC_DIR / "index.html"
        if index_file.is_file():
            return HTMLResponse(content=index_file.read_text(encoding="utf-8"))
        return HTMLResponse(content="<h1>Jarvis Desktop AI API Running</h1>")

    @app.get("/api/status")
    async def get_status() -> JSONResponse:
        voice_state = voice_controller.state if voice_controller else "OFFLINE"
        autostart_active = AutostartManager.is_autostart_enabled()
        return JSONResponse({
            "status": "ready",
            "runtime": "ready",
            "voice": "ready" if voice_controller else "offline",
            "voice_state": voice_state,
            "browser": "idle",
            "websocket": "available",
            "autostart_windows": autostart_active,
            "workspace": str(runtime.settings.resolved_workspace_root),
        })

    @app.get("/api/metrics")
    async def get_metrics() -> JSONResponse:
        return JSONResponse(monitor.get_metrics())

    @app.post("/api/chat")
    async def post_chat(req: ChatRequest) -> JSONResponse:
        command = req.command.strip()
        if not command:
            return JSONResponse({"error": "Command cannot be empty"}, status_code=400)

        # Dispatch asynchronously to prevent blocking server thread
        loop = asyncio.get_running_loop()

        def _exec() -> dict[str, Any]:
            if voice_controller and req.is_voice:
                voice_controller.set_state("THINKING")
            res = runtime.run(command)
            summary = ""
            error = None
            task_state = "completed"
            if res and hasattr(res, "task") and res.task:
                summary = res.task.summary or ""
                error = res.task.error
                task_state = res.task.state.value if hasattr(res.task.state, "value") else str(res.task.state)
            elif res and hasattr(res, "tool_results"):
                outputs = [r.content for r in res.tool_results if r.content]
                summary = "\n".join(outputs)

            if voice_controller and req.is_voice and summary:
                spoken_text = summary[:150]
                voice_controller.speak(spoken_text)
            elif voice_controller:
                voice_controller.set_state("READY")

            return {
                "command": command,
                "summary": summary,
                "error": error,
                "state": task_state,
            }

        result = await loop.run_in_executor(None, _exec)
        return JSONResponse(result)

    @app.post("/api/voice/transcribe")
    async def transcribe_audio(request: Request) -> JSONResponse:
        """Transcribe browser recorded microphone audio using the existing STT provider."""
        if not voice_controller:
            return JSONResponse({"error": "Voice subsystem offline"}, status_code=400)

        # Read recorded audio bytes from request body or multipart form
        audio_bytes = b""
        content_type = request.headers.get("content-type", "")
        if "multipart/form-data" in content_type:
            form = await request.form()
            audio_file = form.get("audio") or form.get("file")
            if audio_file and hasattr(audio_file, "read"):
                audio_bytes = await audio_file.read()
        else:
            audio_bytes = await request.body()

        loop = asyncio.get_running_loop()

        def _do_transcribe() -> dict[str, Any]:
            voice_controller.set_state("TRANSCRIBING")
            if audio_bytes:
                transcript = voice_controller.stt.transcribe(audio_bytes).strip()
            else:
                # Fallback to provider listen() if audio buffer is empty or during mock testing
                buf = voice_controller.stt.listen(timeout=voice_controller.settings.voice_max_record_seconds)
                transcript = voice_controller.stt.transcribe(buf).strip()

            if runtime.events:
                runtime.events.publish(Event(
                    type=EventType.VOICE_TRANSCRIPTION_COMPLETED,
                    task_id="voice",
                    payload={"text": transcript, "source": "voice"}
                ))

            return {"text": transcript, "transcription": transcript, "source": "voice"}

        res = await loop.run_in_executor(None, _do_transcribe)
        return JSONResponse(res)

    @app.post("/api/voice/cancel")
    async def cancel_voice() -> JSONResponse:
        """Cancel active voice command processing."""
        if voice_controller:
            if voice_controller.active_task_id:
                runtime.cancel_task(voice_controller.active_task_id)
            voice_controller.set_state("READY")
        return JSONResponse({"status": "cancelled"})

    @app.post("/api/voice/trigger")
    async def trigger_voice(action: str = "listen") -> JSONResponse:
        """Handle voice microphone click/trigger from Desktop UI."""
        if not voice_controller:
            return JSONResponse({"error": "Voice subsystem offline"}, status_code=400)

        if voice_controller.state != "READY":
            return JSONResponse({"error": "Voice command already processing", "executed": False})

        loop = asyncio.get_running_loop()

        def _exec_voice() -> dict[str, Any]:
            voice_controller.set_state("LISTENING")
            try:
                audio_data = voice_controller.stt.listen(timeout=voice_controller.settings.voice_max_record_seconds)
                voice_controller.set_state("TRANSCRIBING")
                command_text = voice_controller.stt.transcribe(audio_data).strip()
                if not command_text:
                    voice_controller.set_state("READY")
                    return {"transcription": "", "executed": False, "message": "No speech recognized."}

                # Publish VOICE_TRANSCRIPTION_COMPLETED immediately BEFORE task execution starts!
                if runtime.events:
                    runtime.events.publish(Event(
                        type=EventType.VOICE_TRANSCRIPTION_COMPLETED,
                        task_id="voice",
                        payload={"text": command_text, "source": "voice"}
                    ))

                voice_controller.set_state("THINKING")
                res = voice_controller.process_voice_command(command_text)
                return {"transcription": command_text, "executed": True, "result": str(res)}
            except Exception as exc:
                logger.error("VOICE_TRIGGER_FAILED: %s", exc)
                voice_controller.set_state("READY")
                return {"error": str(exc), "executed": False}

        res = await loop.run_in_executor(None, _exec_voice)
        return JSONResponse(res)

    @app.post("/api/settings")
    async def update_settings(settings_upd: SettingsUpdate) -> JSONResponse:
        if settings_upd.autostart_windows is not None:
            AutostartManager.set_autostart(settings_upd.autostart_windows)

        if settings_upd.voice_enabled is not None:
            runtime.settings.voice_enabled = settings_upd.voice_enabled

        return JSONResponse({"success": True, "autostart": AutostartManager.is_autostart_enabled()})

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        await ws.accept()
        active_websockets.add(ws)

        # Send initial status & metrics
        try:
            init_data = {
                "type": "INIT",
                "voice_state": voice_controller.state if voice_controller else "OFFLINE",
                "metrics": monitor.get_metrics(),
            }
            await ws.send_text(json.dumps(init_data))

            # Stream system metrics loop
            while True:
                data = await ws.receive_text()
                # Periodic metric request or heartbeat
                if data == "ping" or data == "get_metrics":
                    metrics = monitor.get_metrics()
                    msg = json.dumps({"type": "SYSTEM_METRICS", "payload": metrics})
                    await ws.send_text(msg)
        except WebSocketDisconnect:
            active_websockets.discard(ws)
        except Exception:
            active_websockets.discard(ws)

    return app
