from __future__ import annotations

import argparse
import logging
import time

from jarvis.config import Settings
from jarvis.ui.desktop_app import launch_native_desktop_gui

logger = logging.getLogger("jarvis.ui.gui")


def _wait_for_server_ready(url: str, timeout: float = 10.0) -> bool:
    """Helper function to poll server status endpoint until 200 OK is returned or timeout expires."""
    import urllib.error
    import urllib.request
    start_time = time.time()
    while time.time() - start_time < timeout:
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "JarvisGUI/2.0"})
            with urllib.request.urlopen(req, timeout=1.0) as resp:
                if resp.status == 200:
                    logger.info("SERVER_READINESS_POLL_SUCCESS url=%s duration=%.2fs", url, time.time() - start_time)
                    return True
        except Exception:
            pass
        time.sleep(0.1)
    logger.warning("SERVER_READINESS_POLL_TIMEOUT url=%s timeout=%.1fs", url, timeout)
    return False


def launch_desktop_gui(
    settings: Settings | None = None,
    port: int = 8767,
    open_browser_window: bool = False,
    minimized: bool = False,
) -> None:
    """Launch Native Windows Desktop Application (PySide6)."""
    cfg = settings or Settings()
    launch_native_desktop_gui(cfg, minimized=minimized)


def main() -> None:
    parser = argparse.ArgumentParser(description="Jarvis Native Windows Desktop AI App")
    parser.add_argument("--port", type=int, default=8767, help="Desktop server port (optional)")
    parser.add_argument("--minimized", action="store_true", help="Start minimized in Windows System Tray")
    args = parser.parse_args()

    launch_desktop_gui(minimized=args.minimized)


if __name__ == "__main__":
    main()
