from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Event, Lock, Thread
from uuid import uuid4

from jarvis.agents.runtime import AgentRuntime
from jarvis.domain.models import ExecutionResult, ScheduledJob
from jarvis.storage.sqlite import SQLiteStore


class BackgroundTaskService:
    """Runs bounded local tasks and recurring jobs without sharing runtime state across threads."""

    def __init__(self, runtime_factory: Callable[[bool], AgentRuntime], store: SQLiteStore) -> None:
        self._runtime_factory = runtime_factory
        self._store = store
        self._executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="jarvis-worker")
        self._futures: dict[str, Future[ExecutionResult]] = {}
        self._lock = Lock()
        self._stop = Event()
        self._thread: Thread | None = None

    def submit(self, command: str, confirmation_granted: bool = False) -> str:
        run_id = str(uuid4())
        def run() -> ExecutionResult:
            runtime = self._runtime_factory(confirmation_granted)
            try:
                return runtime.run(command)
            finally:
                runtime.store.close()
        with self._lock:
            self._futures[run_id] = self._executor.submit(run)
        return run_id

    @property
    def store(self) -> SQLiteStore:
        return self._store

    def result(self, run_id: str) -> ExecutionResult | None:
        with self._lock:
            future = self._futures.get(run_id)
        if future is None or not future.done():
            return None
        return future.result()

    def schedule(self, command: str, interval_seconds: int) -> ScheduledJob:
        now = datetime.now(UTC)
        job = ScheduledJob(command=command, interval_seconds=interval_seconds, next_run_at=now + timedelta(seconds=interval_seconds))
        self._store.save_job(job)
        return job

    def start_scheduler(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = Thread(target=self._scheduler_loop, name="jarvis-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self._executor.shutdown(wait=False, cancel_futures=False)

    def run_due_jobs_once(self) -> int:
        count = 0
        for job in self._store.due_jobs(datetime.now(UTC)):
            run_id = self.submit(job.command)
            job.last_task_id = run_id
            job.next_run_at = datetime.now(UTC) + timedelta(seconds=job.interval_seconds)
            self._store.save_job(job)
            count += 1
        return count

    def _scheduler_loop(self) -> None:
        while not self._stop.wait(1):
            self.run_due_jobs_once()
