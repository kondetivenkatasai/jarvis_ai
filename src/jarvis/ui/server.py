from __future__ import annotations

import argparse
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import AliasChoices, BaseModel, Field

from jarvis.application.factory import create_background_service, create_runtime
from jarvis.application.history import PersistentAssistantState
from jarvis.config import Settings
from jarvis.domain.models import ScheduledJob, Task


class CommandRequest(BaseModel):
    command: str = Field(
        validation_alias=AliasChoices("command", "message"), min_length=1, max_length=10_000
    )
    confirmation_granted: bool = False


class MemoryRequest(BaseModel):
    key: str = Field(min_length=1, max_length=200)
    value: str = Field(max_length=20_000)


class ScheduleRequest(BaseModel):
    command: str = Field(min_length=1, max_length=10_000)
    interval_seconds: int = Field(ge=10, le=31_536_000)


def create_app(settings: Settings | None = None) -> FastAPI:
    config = settings or Settings()
    background = create_background_service(config)
    static_dir = Path(__file__).parent / "static"

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        background.start_scheduler()
        app.state.background = background
        try:
            yield
        finally:
            background.stop()
            background.store.close()

    app = FastAPI(title="Jarvis Local API", version="0.2.0", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(static_dir / "index.html")

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "service": "jarvis"}

    # Stable UI-facing endpoints. The /api routes remain for the bundled local page.
    @app.get("/health")
    def public_health() -> dict[str, str]:
        return health()

    @app.post("/chat")
    def chat(request: CommandRequest) -> dict[str, object]:
        runtime = create_runtime(config, lambda _: request.confirmation_granted)
        try:
            result = runtime.run(request.command)
            return {
                "success": result.task.state.value == "completed",
                "message": result.task.summary or result.task.error or "No result.",
                "task_id": result.task.id,
                "steps": result.task.plan.model_dump(mode="json")["steps"] if result.task.plan else [],
                "task": result.task.model_dump(mode="json"),
                "tool_results": [item.model_dump(mode="json") for item in result.tool_results],
            }
        finally:
            runtime.store.close()

    @app.get("/tools")
    def tools() -> list[dict[str, str]]:
        runtime = create_runtime(config)
        try:
            return [{"name": name, "description": runtime.tools.get(name).description, "permission": runtime.tools.get(name).permission_level.value} for name in runtime.tools.names()]
        finally:
            runtime.store.close()

    @app.get("/memory")
    def public_memories(query: str = "", limit: int = 20) -> list[dict[str, str]]:
        return memories(query, limit)

    @app.post("/memory")
    def public_remember(request: MemoryRequest) -> dict[str, str]:
        return remember(request)

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        await websocket.accept()
        try:
            while True:
                payload = await websocket.receive_json()
                command = str(payload.get("command", "")).strip()
                if not command:
                    await websocket.send_json({"type": "TASK_FAILED", "payload": {"error": "command is required"}})
                    continue
                runtime = create_runtime(config, lambda _, p=payload: bool(p.get("confirmation_granted", False)))
                event_log: list[dict[str, object]] = []
                runtime.events.subscribe(lambda event, el=event_log: el.append({"type": event.type.value.upper(), "task_id": event.task_id, "payload": event.payload}))
                try:
                    result = runtime.run(command)
                    for event in event_log:
                        await websocket.send_json(event)
                    await websocket.send_json({"type": "RESULT", "task": result.task.model_dump(mode="json"), "tool_results": [item.model_dump(mode="json") for item in result.tool_results]})
                finally:
                    runtime.store.close()
        except WebSocketDisconnect:
            return

    @app.post("/api/runs")
    def submit_command(request: CommandRequest) -> dict[str, str]:
        run_id = background.submit(request.command, request.confirmation_granted)
        return {"run_id": run_id, "status": "running"}

    @app.get("/api/runs/{run_id}")
    def run_status(run_id: str) -> dict[str, object]:
        result = background.result(run_id)
        if result is None:
            return {"run_id": run_id, "status": "running"}
        return {"run_id": run_id, "status": "completed", "task": result.task.model_dump(mode="json"), "tool_results": [item.model_dump(mode="json") for item in result.tool_results]}

    @app.get("/tasks")
    @app.get("/api/tasks")
    def tasks(limit: int = 20) -> list[Task]:
        runtime = create_runtime(config)
        try:
            return PersistentAssistantState(runtime.store, runtime.store).recent_tasks(limit)
        finally:
            runtime.store.close()

    @app.get("/tasks/{task_id}")
    @app.get("/api/tasks/{task_id}")
    def get_task(task_id: str) -> Task:
        runtime = create_runtime(config)
        try:
            task = PersistentAssistantState(runtime.store, runtime.store).task(task_id)
            if not task:
                raise HTTPException(status_code=404, detail="Task not found")
            return task
        finally:
            runtime.store.close()

    @app.post("/tasks/{task_id}/cancel")
    @app.post("/api/tasks/{task_id}/cancel")
    def cancel_task(task_id: str) -> dict[str, bool]:
        runtime = create_runtime(config)
        try:
            cancelled = runtime.cancel_task(task_id)
            if not cancelled:
                raise HTTPException(status_code=400, detail="Task could not be cancelled")
            return {"cancelled": True}
        finally:
            runtime.store.close()

    @app.post("/tasks/{task_id}/pause")
    @app.post("/api/tasks/{task_id}/pause")
    def pause_task(task_id: str) -> dict[str, bool]:
        runtime = create_runtime(config)
        try:
            paused = runtime.pause_task(task_id)
            if not paused:
                raise HTTPException(status_code=400, detail="Task could not be paused")
            return {"paused": True}
        finally:
            runtime.store.close()

    @app.post("/tasks/{task_id}/resume")
    @app.post("/api/tasks/{task_id}/resume")
    def resume_task(task_id: str) -> dict[str, object]:
        runtime = create_runtime(config)
        try:
            res = runtime.resume_task(task_id)
            if not res:
                raise HTTPException(status_code=400, detail="Task could not be resumed")
            return {"resumed": True, "task": res.task.model_dump(mode="json")}
        finally:
            runtime.store.close()

    @app.post("/tasks/{task_id}/confirmation")
    @app.post("/api/tasks/{task_id}/confirmation")
    def confirm_task(task_id: str, confirmation: dict[str, bool]) -> dict[str, object]:
        runtime = create_runtime(config, lambda _: confirmation.get("approved", True))
        try:
            res = runtime.resume_task(task_id)
            return {"status": "processed", "task": res.task.model_dump(mode="json") if res else None}
        finally:
            runtime.store.close()


    @app.get("/api/memories")
    def memories(query: str = "", limit: int = 20) -> list[dict[str, str]]:
        runtime = create_runtime(config)
        try:
            state = PersistentAssistantState(runtime.store, runtime.store)
            return [{"key": key, "value": value} for key, value in state.search_memories(query, limit)]
        finally:
            runtime.store.close()

    @app.put("/api/memories")
    def remember(request: MemoryRequest) -> dict[str, str]:
        runtime = create_runtime(config)
        try:
            PersistentAssistantState(runtime.store, runtime.store).remember(request.key, request.value)
            return {"status": "saved", "key": request.key}
        finally:
            runtime.store.close()

    @app.delete("/api/memories/{key}")
    def forget(key: str) -> dict[str, bool]:
        runtime = create_runtime(config)
        try:
            return {"deleted": PersistentAssistantState(runtime.store, runtime.store).forget(key)}
        finally:
            runtime.store.close()

    @app.post("/api/schedules")
    def schedule(request: ScheduleRequest) -> ScheduledJob:
        return background.schedule(request.command, request.interval_seconds)

    @app.get("/api/schedules")
    def schedules() -> list[ScheduledJob]:
        return background.store.list_jobs()

    @app.delete("/api/schedules/{job_id}")
    def cancel_schedule(job_id: str) -> dict[str, bool]:
        deleted = background.store.cancel_job(job_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Schedule not found")
        return {"cancelled": True}

    return app


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the Jarvis local web UI and API.")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args()
    settings = Settings()
    uvicorn.run(create_app(settings), host=args.host or settings.server_host, port=args.port or settings.server_port)


if __name__ == "__main__":
    main()
