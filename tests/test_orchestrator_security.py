from pathlib import Path

from jarvis.application.factory import create_runtime
from jarvis.application.process_manager import ProcessManager
from jarvis.config import Settings
from jarvis.domain.models import TaskState


def test_confirmation_denial_stops_task(tmp_path: Path) -> None:
    # Confirmation requester returns False (denied)
    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"), requester=lambda _: False)
    try:
        # Dev server start requires confirmation
        res = runtime.run("Start my React application and open it in the browser.")
        assert res.task.state == TaskState.CANCELLED
        assert "Cancelled: permission" in res.task.summary
    finally:
        runtime.store.close()


def test_blocked_security_command_rejection(tmp_path: Path) -> None:
    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"), requester=lambda _: False)
    try:
        # Blocked security command
        res = runtime.run("Set-MpPreference -DisableRealtimeMonitoring $true")
        assert res.task.state in {TaskState.CANCELLED, TaskState.FAILED}
    finally:
        runtime.store.close()



def test_process_manager_ownership_isolation(tmp_path: Path) -> None:
    pm = ProcessManager()
    jproc = pm.start_process("python --version", tmp_path)

    # Can stop Jarvis-owned process
    stop_res = pm.stop_process(jproc.process_id)
    assert stop_res["stopped"] is True

    # Trying to stop non-existent or unowned process ID
    invalid_res = pm.stop_process("non-existent-pid-12345")
    assert invalid_res["stopped"] is False
