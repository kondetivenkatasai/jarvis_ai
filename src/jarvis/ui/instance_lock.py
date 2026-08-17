from __future__ import annotations

import logging
import os
from typing import Any

logger = logging.getLogger("jarvis.ui.instance_lock")


class SingleInstanceLock:
    """Ensures only ONE instance of Jarvis Desktop AI runs at any time on Windows."""

    def __init__(self, lock_name: str = "JarvisDesktopAI_SingleInstanceMutex") -> None:
        self.lock_name = lock_name
        self._mutex: Any | None = None
        self._is_acquired = False

    def acquire(self) -> bool:
        """Attempt to acquire named Windows Mutex for single instance locking."""
        if os.name != "nt":
            self._is_acquired = True
            return True

        try:
            import ctypes
            # Create or open named Mutex
            mutex = ctypes.windll.kernel32.CreateMutexW(None, False, f"Local\\{self.lock_name}")
            last_error = ctypes.windll.kernel32.GetLastError()

            # ERROR_ALREADY_EXISTS = 183
            if last_error == 183:
                logger.warning("DUPLICATE_INSTANCE_DETECTED lock_name=%s. Exiting duplicate process.", self.lock_name)
                if mutex:
                    ctypes.windll.kernel32.CloseHandle(mutex)
                self._is_acquired = False
                return False

            self._mutex = mutex
            self._is_acquired = True
            logger.info("SINGLE_INSTANCE_LOCK_ACQUIRED lock_name=%s", self.lock_name)
            return True
        except Exception as exc:
            logger.warning("SINGLE_INSTANCE_LOCK_ERROR: %s. Continuing launch.", exc)
            self._is_acquired = True
            return True

    def release(self) -> None:
        """Release named Windows Mutex on clean process shutdown."""
        if os.name == "nt" and self._mutex and self._is_acquired:
            try:
                import ctypes
                ctypes.windll.kernel32.CloseHandle(self._mutex)
                logger.info("SINGLE_INSTANCE_LOCK_RELEASED lock_name=%s", self.lock_name)
            except Exception as exc:
                logger.warning("SINGLE_INSTANCE_LOCK_RELEASE_ERROR: %s", exc)
            finally:
                self._mutex = None
                self._is_acquired = False
