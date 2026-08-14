from datetime import UTC, datetime, timedelta

from jarvis.domain.models import ScheduledJob
from jarvis.storage.sqlite import SQLiteStore


def test_sqlite_schedule_persistence_and_cancellation(tmp_path) -> None:
    store = SQLiteStore(tmp_path / "jarvis.sqlite3")
    job = ScheduledJob(command="calculate 2 + 2", interval_seconds=10, next_run_at=datetime.now(UTC) - timedelta(seconds=1))
    store.save_job(job)
    assert [item.id for item in store.due_jobs(datetime.now(UTC))] == [job.id]
    assert store.cancel_job(job.id)
    assert store.due_jobs(datetime.now(UTC)) == []
    store.close()
