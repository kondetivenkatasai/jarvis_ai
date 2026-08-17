from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def auto_resource_teardown():
    """Clean up Jarvis-owned subprocesses and browser profiles at test completion."""
    yield
    try:
        from jarvis.application.process_manager import ProcessManager
        pm = ProcessManager()
        if hasattr(pm, "_processes") and pm._processes:
            pm.cleanup_all()
    except Exception:
        pass

    try:
        from jarvis.browser.manager import BrowserManager, _release_profile_locks
        if hasattr(BrowserManager, "_instances") and BrowserManager._instances:
            BrowserManager.cleanup_all_instances(force=True)
            import os
            from pathlib import Path
            pytest_temp = Path("data/pytest_temp").resolve()
            if os.name == "nt":
                _release_profile_locks(pytest_temp)
    except Exception:
        pass
