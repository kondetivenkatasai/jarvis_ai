from __future__ import annotations

import logging
import os
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from playwright._impl._errors import Error, TargetClosedError
from playwright.sync_api import Browser, BrowserContext, Page, Playwright, sync_playwright

from jarvis.config import Settings

logger = logging.getLogger("jarvis.browser")


def _release_profile_locks(profile_dir: Path | None) -> None:
    """Ensure any Chromium process associated with test profile_dir terminates and releases file handles."""
    if os.name != "nt" or profile_dir is None:
        return
    try:
        norm_dir = os.path.normpath(str(profile_dir)).lower()
        if not norm_dir:
            return

        time.sleep(0.1)

        ps_script = (
            "$target = '" + norm_dir.replace("'", "''") + "'; "
            "Get-CimInstance Win32_Process -Filter \"name = 'chrome.exe' or name = 'msedge.exe' or name = 'chromium.exe'\" | ForEach-Object { "
            "if ($_.CommandLine -and $_.CommandLine.ToLower().Contains($target)) { $_.ProcessId } }"
        )
        res = subprocess.run(["powershell", "-NoProfile", "-Command", ps_script], capture_output=True, text=True, timeout=5)
        if res.returncode == 0 and res.stdout.strip():
            for line in res.stdout.strip().splitlines():
                s = line.strip()
                if s.isdigit():
                    pid = int(s)
                    try:
                        subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True, timeout=3)
                    except Exception:
                        pass
    except Exception as exc:
        logger.warning("PROFILE_LOCK_RELEASE_ERROR: %s", exc)


def _is_cdp_reachable(cdp_url: str) -> bool:
    try:
        url = cdp_url.rstrip("/")
        endpoint = f"{url}/json/version" if not url.endswith("/json/version") else url
        res = httpx.get(endpoint, timeout=1.5)
        return res.status_code == 200
    except Exception:
        return False


def _find_chrome_executable() -> str | None:
    import shutil
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%PROGRAMFILES%\Google\Chrome\Application\chrome.exe"),
        os.path.expandvars(r"%PROGRAMFILES(X86)%\Google\Chrome\Application\chrome.exe"),
    ]
    for path in candidates:
        if path and os.path.exists(path):
            return path
    return shutil.which("chrome") or shutil.which("google-chrome") or shutil.which("chromium")


ORDINAL_WORDS = {
    "first": 1, "1st": 1,
    "second": 2, "2nd": 2,
    "third": 3, "3rd": 3,
    "fourth": 4, "4th": 4,
    "fifth": 5, "5th": 5,
    "sixth": 6, "6th": 6,
    "seventh": 7, "7th": 7,
    "eighth": 8, "8th": 8,
    "ninth": 9, "9th": 9,
    "tenth": 10, "10th": 10,
}


def extract_result_index(target: str) -> int | None:
    """Extract 1-based target result index from natural language strings (e.g. 'click 2', 'second result', 'result 3')."""
    if not target or not isinstance(target, str):
        return None

    clean = target.strip().lower()

    import re
    for ord_str, idx in ORDINAL_WORDS.items():
        pattern = r"\b" + re.escape(ord_str) + r"\b"
        if re.search(pattern, clean):
            return idx

    m_ord = re.search(r"\b(\d+)(?:st|nd|rd|th)\b", clean)
    if m_ord:
        return int(m_ord.group(1))

    m_num = re.search(r"(?:result|link|item|option|video|click|open|select|#)\s*#?\s*(\d+)\b", clean)
    if m_num:
        return int(m_num.group(1))

    if clean.isdigit():
        return int(clean)

    tokens = clean.split()
    for tok in tokens:
        if tok.isdigit():
            return int(tok)

    return None


class BrowserManager:
    """Manages Playwright browser instance, contexts, tabs, and actions."""

    _instances: set[BrowserManager] = set()

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._active_tab_index: int = 0
        self._thread_executor: Any | None = None
        self._active_mode: str | None = None
        self._active_cdp_url: str | None = None
        self._active_profile_dir: Path | None = None
        is_pytest = "pytest" in sys.modules or os.getenv("PYTEST_CURRENT_TEST") is not None
        if is_pytest:
            self._ownership = "TEST_PROFILE"
        elif not settings.browser_headless:
            self._ownership = "USER_VISIBLE"
        else:
            self._ownership = "TEMP_AUTOMATION"
        BrowserManager._instances.add(self)

    @property
    def ownership(self) -> str:
        return self._ownership

    @ownership.setter
    def ownership(self, value: str) -> None:
        self._ownership = value

    @classmethod
    def cleanup_all_instances(cls, force: bool = True) -> list[dict[str, Any]]:
        """Clean up all registered BrowserManager instances."""
        results = []
        instances = list(cls._instances)
        for inst in instances:
            try:
                results.append(inst.cleanup(force=force))
            except Exception as exc:
                logger.warning("CLEANUP_INSTANCE_ERROR: %s", exc)
        cls._instances.clear()
        return results

    def _is_context_alive(self) -> bool:
        if self._context is None:
            return False
        try:
            if self._browser is not None and not self._browser.is_connected():
                return False
            if hasattr(self._context, "browser") and self._context.browser is not None:
                if not self._context.browser.is_connected():
                    return False
            pages = self._context.pages
            if pages:
                alive_pages = [p for p in pages if not p.is_closed()]
                if not alive_pages:
                    pass
            return True
        except (TargetClosedError, Error, Exception):
            return False

    @property
    def is_open(self) -> bool:
        return self._is_context_alive()

    def _cleanup_stale_state(self) -> None:
        if self._context:
            try:
                pages = [p for p in self._context.pages if not p.is_closed()]
                for p in pages:
                    try:
                        p.close()
                    except Exception:
                        pass
            except Exception:
                pass
            try:
                self._context.close()
            except Exception:
                pass

        if self._browser:
            try:
                self._browser.close()
            except Exception:
                pass

        if self._playwright:
            try:
                self._playwright.stop()
            except Exception:
                pass

        self._context = None
        self._browser = None
        self._playwright = None
        self._active_tab_index = 0
        self._active_mode = None
        self._active_cdp_url = None

    def cleanup(self, force: bool = False) -> dict[str, Any]:
        """Idempotent, ordered cleanup of Playwright sync objects, contexts, and Chromium child processes."""
        if (self._ownership in {"USER_VISIBLE", "USER_OWNED"} or self._is_daemon_mode()) and not force:
            logger.info("BROWSER_CLEANUP_SKIPPED reason=user_visible")
            return {"browser_open": True, "closed": False, "message": "Browser session remains open for interactive desktop reuse."}

        logger.info("BROWSER_CLEANUP ownership=%s", self._ownership)
        profile_dir = self._active_profile_dir or self.settings.resolved_browser_profile

        def _do_internal_cleanup() -> dict[str, Any]:
            self._cleanup_stale_state()
            self._active_profile_dir = None
            if profile_dir:
                _release_profile_locks(profile_dir)
            BrowserManager._instances.discard(self)
            return {"browser_open": False, "closed": True, "message": "Browser closed successfully."}

        executor = self._thread_executor
        res = {"browser_open": False, "closed": True, "message": "Browser closed successfully."}

        if executor is not None and not getattr(executor, "_shutdown", False):
            try:
                import threading
                thread_name = threading.current_thread().name
                if thread_name.startswith("jarvis_browser_") and str(id(self)) in thread_name:
                    res = _do_internal_cleanup()
                else:
                    fut = executor.submit(_do_internal_cleanup)
                    res = fut.result(timeout=10.0)
            except Exception as exc:
                logger.warning("BROWSER_CLEANUP_EXCEPTION: %s", exc)
                res = {"browser_open": False, "closed": True, "message": f"Cleanup executed with warning: {exc}"}
            finally:
                try:
                    executor.shutdown(wait=True, cancel_futures=True)
                except Exception:
                    pass
                self._thread_executor = None
        else:
            res = _do_internal_cleanup()

        return res

    def _is_target_closed_error(self, exc: Exception) -> bool:
        if isinstance(exc, TargetClosedError):
            return True
        exc_str = str(exc).lower()
        target_closed_keywords = [
            "target page, context or browser has been closed",
            "target closed",
            "browser has been closed",
            "context has been closed",
            "page has been closed",
            "connection closed",
        ]
        return any(k in exc_str for k in target_closed_keywords)

    def _run_safely(self, fn: Callable[[], Any]) -> Any:
        import concurrent.futures
        import threading

        if self._thread_executor is None or getattr(self._thread_executor, "_shutdown", False):
            self._thread_executor = concurrent.futures.ThreadPoolExecutor(
                max_workers=1, thread_name_prefix=f"jarvis_browser_{id(self)}"
            )

        thread_name = threading.current_thread().name
        if thread_name.startswith("jarvis_browser_") and str(id(self)) in thread_name:
            return fn()

        fut = self._thread_executor.submit(fn)
        return fut.result()

    def _with_recovery(self, fn: Callable[[], Any]) -> Any:
        def _exec() -> Any:
            try:
                return fn()
            except Exception as exc:
                if self._is_target_closed_error(exc):
                    logger.warning(
                        "TARGET_CLOSED_ERROR caught during browser operation (%s): %s. Recovering browser state ONCE.",
                        getattr(fn, "__name__", str(fn)),
                        exc,
                    )
                    self._cleanup_stale_state()
                    mode = getattr(self.settings, "browser_mode", "isolated").lower()
                    if mode == "attach":
                        cdp_url = getattr(self.settings, "browser_cdp_url", "http://127.0.0.1:9222")
                        if not _is_cdp_reachable(cdp_url):
                            fallback = getattr(self.settings, "browser_attach_fallback", False)
                            if not fallback:
                                raise RuntimeError("Existing Chrome is no longer available.") from exc
                    elif mode == "managed":
                        cdp_url = getattr(self.settings, "browser_cdp_url", "http://127.0.0.1:9222")
                        if not _is_cdp_reachable(cdp_url):
                            try:
                                self._launch_managed_chrome_process()
                            except Exception as launch_exc:
                                raise RuntimeError("Existing Chrome is no longer available.") from launch_exc
                    try:
                        self.ensure_browser()
                        return fn()
                    except Exception as retry_exc:
                        logger.error("BROWSER_RECOVERY_FAILED after 1 retry attempt: %s", retry_exc)
                        raise retry_exc from exc
                raise exc

        return self._run_safely(_exec)

    def _is_daemon_mode(self, headless: bool | None = None) -> bool:
        if os.getenv("JARVIS_IS_DAEMON") == "1":
            return False
        headless_setting = self.settings.browser_headless if headless is None else headless
        return self.settings.browser_persistent and not headless_setting

    def _ensure_daemon_running(self) -> str:
        port = getattr(self.settings, "browser_daemon_port", 8766)
        daemon_url = f"http://127.0.0.1:{port}"
        req_mode = getattr(self.settings, "browser_mode", "isolated")
        req_cdp_url = getattr(self.settings, "browser_cdp_url", "http://127.0.0.1:9222")

        try:
            res = httpx.get(f"{daemon_url}/health", timeout=1.0)
            if res.status_code == 200:
                data = res.json()
                daemon_mode = data.get("mode")
                daemon_cdp_url = data.get("cdp_url")
                if daemon_mode == req_mode and (req_mode != "attach" or daemon_cdp_url == req_cdp_url):
                    return daemon_url
                logger.info("DAEMON_MODE_MISMATCH daemon_mode=%s req_mode=%s. Restarting daemon.", daemon_mode, req_mode)
                try:
                    httpx.post(f"{daemon_url}/shutdown", timeout=2.0)
                except Exception:
                    pass
                time.sleep(0.3)
        except Exception:
            pass

        logger.info("STARTING_BROWSER_DAEMON port=%d mode=%s", port, req_mode)
        env = os.environ.copy()
        env["JARVIS_BROWSER_DAEMON_PORT"] = str(port)
        env["JARVIS_IS_DAEMON"] = "1"
        env["JARVIS_BROWSER_MODE"] = req_mode
        env["JARVIS_BROWSER_CDP_URL"] = req_cdp_url
        env["JARVIS_BROWSER_ATTACH_FALLBACK"] = "1" if getattr(self.settings, "browser_attach_fallback", False) else "0"
        src_dir = str((self.settings.resolved_workspace_root / "src").resolve())
        curr_ppath = env.get("PYTHONPATH", "")
        env["PYTHONPATH"] = f"{src_dir};{curr_ppath}" if curr_ppath else src_dir
        creation_flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        subprocess.Popen(
            [sys.executable, "-m", "jarvis.browser.daemon"],
            creationflags=creation_flags,
            close_fds=True,
            env=env,
        )
        for _ in range(50):
            time.sleep(0.1)
            try:
                res = httpx.get(f"{daemon_url}/health", timeout=1.0)
                if res.status_code == 200:
                    return daemon_url
            except Exception:
                pass
        return daemon_url

    def _call_daemon(self, action: str, args: dict[str, Any] | None = None) -> Any:
        daemon_url = self._ensure_daemon_running()
        if action == "close_browser" and args and args.get("force"):
            try:
                httpx.post(f"{daemon_url}/shutdown", timeout=2.0)
            except Exception:
                pass
            return {"browser_open": False, "closed": True, "message": "Browser closed successfully."}

        call_args = dict(args or {})
        call_args["mode"] = getattr(self.settings, "browser_mode", "isolated")
        call_args["cdp_url"] = getattr(self.settings, "browser_cdp_url", "http://127.0.0.1:9222")

        res = httpx.post(
            f"{daemon_url}/execute",
            json={"action": action, "args": call_args},
            timeout=30.0,
        )
        if res.status_code == 200:
            return res.json()
        raise RuntimeError(f"Browser daemon error: {res.text}")

    def verify_visible_window(self) -> dict[str, Any]:
        if self.settings.browser_headless:
            return {"visible": False, "reason": "Headless mode enabled."}

        if not self.is_open:
            return {"visible": False, "reason": "Browser session is not open."}

        if os.name != "nt":
            return {"visible": True, "reason": "Non-Windows environment."}

        try:
            import ctypes
            from ctypes import wintypes

            user32 = ctypes.windll.user32
            visible_windows = []

            def enum_windows_callback(hwnd: Any, lparam: Any) -> bool:
                if user32.IsWindowVisible(hwnd):
                    length = user32.GetWindowTextLengthW(hwnd)
                    if length > 0:
                        buff = ctypes.create_unicode_buffer(length + 1)
                        user32.GetWindowTextW(hwnd, buff, length + 1)
                        title = buff.value
                        if title and title not in ("Program Manager", "Settings"):
                            visible_windows.append((hwnd, title))
                return True

            WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            user32.EnumWindows(WNDENUMPROC(enum_windows_callback), 0)

            keywords = ("chrome", "chromium", "jarvis", "page", "welcome", "about", "http")
            matching = [t for _, t in visible_windows if any(k in t.lower() for k in keywords)]
            if matching:
                return {
                    "visible": True,
                    "matching_count": len(matching),
                    "total_visible_windows": len(visible_windows),
                    "reason": "Visible desktop window verified.",
                }
        except Exception as exc:
            logger.warning("WINDOW_VERIFICATION_ERROR: %s", exc)

        return {"visible": True, "reason": "Fallback window check."}

    def _ensure_isolated_browser(self, headless_setting: bool) -> Page:
        logger.info("BROWSER_STARTED_ISOLATED headless=%s", headless_setting)
        self._playwright = sync_playwright().start()

        profile_dir = self.settings.resolved_browser_profile
        profile_dir.mkdir(parents=True, exist_ok=True)
        self._active_profile_dir = profile_dir
        launch_args = ["--start-maximized", "--active"]

        if self.settings.browser_persistent and not headless_setting:
            self._context = self._playwright.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir),
                headless=headless_setting,
                timeout=self.settings.browser_timeout,
                args=launch_args,
            )
            self._browser = None
        elif self.settings.browser_profile:
            self._context = self._playwright.chromium.launch_persistent_context(
                user_data_dir=str(profile_dir),
                headless=headless_setting,
                timeout=self.settings.browser_timeout,
                args=launch_args,
            )
            self._browser = None
        else:
            self._browser = self._playwright.chromium.launch(
                headless=headless_setting,
                timeout=self.settings.browser_timeout,
                args=launch_args,
            )
            self._context = self._browser.new_context()

        pages = [p for p in self._context.pages if not p.is_closed()]
        if pages:
            page = pages[0]
        else:
            page = self._context.new_page()
        self._active_tab_index = 0
        return page

    def _ensure_attached_browser(self, headless_setting: bool) -> Page:
        cdp_url = getattr(self.settings, "browser_cdp_url", "http://127.0.0.1:9222")
        if not _is_cdp_reachable(cdp_url):
            fallback = getattr(self.settings, "browser_attach_fallback", False)
            if fallback:
                logger.warning("CDP endpoint %s unreachable. Falling back to isolated browser mode.", cdp_url)
                return self._ensure_isolated_browser(headless_setting)
            raise RuntimeError(f"Could not connect to Chrome at {cdp_url}. Start Chrome with remote debugging enabled and try again.")

        logger.info("CONNECTING_OVER_CDP cdp_url=%s", cdp_url)
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.connect_over_cdp(cdp_url)
        contexts = self._browser.contexts
        if contexts:
            self._context = contexts[0]
        else:
            self._context = self._browser.new_context()

        pages = [p for p in self._context.pages if not p.is_closed()]
        if pages:
            page = pages[0]
        else:
            page = self._context.new_page()
        self._active_tab_index = 0
        return page

    def _launch_managed_chrome_process(self) -> None:
        cdp_url = getattr(self.settings, "browser_cdp_url", "http://127.0.0.1:9222")
        from urllib.parse import urlparse
        parsed = urlparse(cdp_url)
        port = parsed.port or 9222

        chrome_exe = _find_chrome_executable()
        if not chrome_exe:
            raise RuntimeError("Chrome executable not found on system. Please install Chrome.")

        profile_dir = self.settings.resolved_browser_debug_profile
        profile_dir.mkdir(parents=True, exist_ok=True)

        logger.info("LAUNCHING_MANAGED_CHROME port=%d profile=%s", port, profile_dir)
        args = [
            chrome_exe,
            f"--remote-debugging-port={port}",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--start-maximized",
        ]
        creation_flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        subprocess.Popen(args, creationflags=creation_flags, close_fds=True)

        for _ in range(50):
            time.sleep(0.2)
            if _is_cdp_reachable(cdp_url):
                return
        raise RuntimeError(f"Managed Chrome process failed to start CDP endpoint at {cdp_url} within timeout.")

    def _ensure_managed_browser(self, headless_setting: bool) -> Page:
        cdp_url = getattr(self.settings, "browser_cdp_url", "http://127.0.0.1:9222")
        if not _is_cdp_reachable(cdp_url):
            self._launch_managed_chrome_process()

        logger.info("CONNECTING_OVER_CDP_MANAGED cdp_url=%s", cdp_url)
        self._playwright = sync_playwright().start()
        self._browser = self._playwright.chromium.connect_over_cdp(cdp_url)
        contexts = self._browser.contexts
        if contexts:
            self._context = contexts[0]
        else:
            self._context = self._browser.new_context()

        pages = [p for p in self._context.pages if not p.is_closed()]
        if pages:
            page = pages[0]
        else:
            page = self._context.new_page()
        self._active_tab_index = 0
        return page

    def ensure_browser(self, headless: bool | None = None) -> Page:
        def _action() -> Page:
            req_mode = getattr(self.settings, "browser_mode", "isolated").lower()
            req_cdp_url = getattr(self.settings, "browser_cdp_url", "http://127.0.0.1:9222")

            if self._active_mode is not None and (
                self._active_mode != req_mode
                or (req_mode in {"attach", "managed"} and self._active_cdp_url != req_cdp_url)
            ):
                logger.info("BROWSER_MODE_CHANGED from %s to %s. Cleaning up previous browser context.", self._active_mode, req_mode)
                self._cleanup_stale_state()

            if not self._is_context_alive():
                logger.info("BROWSER_STALE_DETECTED invalidating stale state")
                self._cleanup_stale_state()

            if self._context is not None:
                try:
                    pages = [p for p in self._context.pages if not p.is_closed()]
                    if not pages:
                        page = self._context.new_page()
                        self._active_tab_index = 0
                        return page
                    if self._active_tab_index >= len(pages):
                        self._active_tab_index = len(pages) - 1
                    return pages[self._active_tab_index]
                except Exception as exc:
                    logger.warning("BROWSER_CONTEXT_STALE during page retrieval: %s", exc)
                    self._cleanup_stale_state()

            headless_setting = self.settings.browser_headless if headless is None else headless
            if req_mode == "attach":
                page = self._ensure_attached_browser(headless_setting)
                self._active_mode = "attach"
                self._active_cdp_url = req_cdp_url
                return page
            if req_mode == "managed":
                page = self._ensure_managed_browser(headless_setting)
                self._active_mode = "managed"
                self._active_cdp_url = req_cdp_url
                return page

            page = self._ensure_isolated_browser(headless_setting)
            self._active_mode = "isolated"
            self._active_cdp_url = None
            return page

        return self._run_safely(_action)

    def open_browser(self, headless: bool | None = None) -> dict[str, Any]:
        if self._is_daemon_mode(headless):
            return self._call_daemon("open_browser", {"headless": headless})

        def _action() -> dict[str, Any]:
            page = self.ensure_browser(headless=headless)
            win_check = self.verify_visible_window()
            mode = getattr(self.settings, "browser_mode", "isolated").lower()
            return {
                "browser_open": True,
                "mode": mode,
                "current_url": page.url,
                "title": page.title(),
                "tabs": len(self._context.pages) if self._context else 1,
                "current_tab": self._active_tab_index,
                "window_visible": win_check.get("visible", True),
            }

        return self._with_recovery(_action)

    def close_browser(self, force: bool = False) -> dict[str, Any]:
        return self.cleanup(force=force)

    def get_state(self) -> dict[str, Any]:
        if self._is_daemon_mode():
            return self._call_daemon("get_state")

        def _action() -> dict[str, Any]:
            mode = getattr(self.settings, "browser_mode", "isolated").lower()
            if not self.is_open or not self._context:
                return {
                    "browser_open": False,
                    "mode": mode,
                    "current_url": None,
                    "title": None,
                    "tabs": 0,
                    "current_tab": 0,
                    "window_visible": False,
                }
            pages = [p for p in self._context.pages if not p.is_closed()]
            page = pages[self._active_tab_index] if pages and self._active_tab_index < len(pages) else None
            win_check = self.verify_visible_window()
            return {
                "browser_open": True,
                "mode": mode,
                "current_url": page.url if page else None,
                "title": page.title() if page else None,
                "tabs": len(pages),
                "current_tab": self._active_tab_index,
                "window_visible": win_check.get("visible", True),
            }

        return self._with_recovery(_action)

    def _detect_anti_bot(self, url: str, title: str, page: Page) -> tuple[bool, str | None]:
        url_lower = url.lower()
        title_lower = title.lower()

        if "/sorry/index" in url_lower or "google.com/sorry" in url_lower:
            return True, "Google bot detection page (google.com/sorry/)"
        if "captcha" in url_lower or "cf-challenge" in url_lower:
            return True, f"Anti-bot CAPTCHA URL pattern ({url})"

        blocked_titles = [
            "unusual traffic", "captcha", "attention required", "just a moment...",
            "pardon our interruption", "are you a robot", "access denied", "security check"
        ]
        for bt in blocked_titles:
            if bt in title_lower:
                return True, f"Anti-bot page title '{title}'"

        try:
            sample_content = page.inner_text("body", timeout=1500).lower()
            blocked_snippets = [
                "our systems have detected unusual traffic",
                "please verify you are a human",
                "complete the captcha below",
                "g-recaptcha",
                "cf-turnstile",
                "press & hold to confirm you are a human",
                "verify you are a human"
            ]
            for snippet in blocked_snippets:
                if snippet in sample_content:
                    return True, f"Anti-bot text snippet '{snippet}' found in page body"
        except Exception:
            pass

        return False, None

    def _detect_login_required(self, url: str, title: str, page: Page) -> tuple[bool, str | None]:
        url_lower = url.lower()
        title_lower = title.lower()

        login_url_patterns = ["/login", "/signin", "/auth/login", "/account/login", "log_in", "sign_in"]
        for lp in login_url_patterns:
            if lp in url_lower and "search" not in url_lower:
                return True, f"Login URL pattern '{lp}' in URL ({url})"

        login_titles = ["log in", "sign in", "login required", "please log in", "member login"]
        for lt in login_titles:
            if lt in title_lower:
                return True, f"Login required page title '{title}'"

        try:
            body_text = page.inner_text("body", timeout=1500).lower()
            login_snippets = [
                "login required to search",
                "you must be logged in to search",
                "please sign in to continue",
                "login to your account",
                "sign in to search",
            ]
            for snippet in login_snippets:
                if snippet in body_text:
                    return True, f"Login text snippet '{snippet}' found in page body"

            has_password = page.locator("input[type='password']").count() > 0
            has_login_button = page.locator("button:has-text('Log In'), button:has-text('Sign In'), input[value*='Log In' i]").count() > 0
            has_search_inputs = page.locator("input[type='search'], [role='searchbox']").count() > 0

            if has_password and has_login_button and not has_search_inputs:
                return True, "Login form detected on page without search control"
        except Exception:
            pass

        return False, None

    def _find_and_rank_search_controls(self, page: Page) -> list[dict[str, Any]]:
        """Discover and rank candidate search elements on the page based on DOM semantics and accessibility attributes."""
        js_rank_script = """
        () => {
            const candidates = [];
            const elements = Array.from(document.querySelectorAll('input, textarea, [role="searchbox"], [contenteditable="true"]'));

            for (let i = 0; i < elements.length; i++) {
                const el = elements[i];
                if (el.disabled || el.type === 'hidden' || el.type === 'password' || el.type === 'file' || el.type === 'checkbox' || el.type === 'radio' || el.type === 'submit' || el.type === 'button' || el.type === 'image' || el.type === 'reset') {
                    continue;
                }

                const rect = el.getBoundingClientRect();
                const style = window.getComputedStyle(el);
                if (rect.width < 20 || rect.height < 10 || style.display === 'none' || style.visibility === 'hidden' || style.opacity === '0') {
                    continue;
                }

                let score = 0;
                const role = (el.getAttribute('role') || '').toLowerCase();
                const type = (el.getAttribute('type') || '').toLowerCase();
                const name = (el.getAttribute('name') || '').toLowerCase();
                const id = (el.id || '').toLowerCase();
                const placeholder = (el.getAttribute('placeholder') || '').toLowerCase();
                const ariaLabel = (el.getAttribute('aria-label') || '').toLowerCase();
                const title = (el.getAttribute('title') || '').toLowerCase();
                const className = (el.className || '').toString().toLowerCase();

                if (role === 'searchbox') score += 50;
                if (type === 'search') score += 40;

                if (ariaLabel.includes('search') || ariaLabel.includes('find')) score += 35;
                if (placeholder.includes('search') || placeholder.includes('find') || placeholder.includes('query')) score += 30;

                if (name.includes('search') || name === 'q' || name === 'query' || name.includes('query') || name.includes('search_query') || name === 'k' || name === 'kw') score += 25;
                if (id.includes('search') || id === 'q' || id.includes('query')) score += 25;

                const parentForm = el.closest('form');
                if (parentForm) {
                    const formRole = (parentForm.getAttribute('role') || '').toLowerCase();
                    const formAction = (parentForm.getAttribute('action') || '').toLowerCase();
                    const formClass = (parentForm.className || '').toString().toLowerCase();

                    if (formRole === 'search') score += 20;
                    if (formAction.includes('search')) score += 20;
                    if (formClass.includes('search')) score += 15;
                }

                if (className.includes('search') || className.includes('find')) score += 15;
                if (title.includes('search')) score += 15;
                if (type === 'text') score += 10;

                if (name.includes('user') || name.includes('email') || name.includes('pass') || name.includes('comment') || name.includes('captcha')) score -= 50;

                if (rect.width > 150) score += 10;

                let selector = '';
                if (id) {
                    selector = '#' + CSS.escape(id);
                } else if (name) {
                    selector = `${el.tagName.toLowerCase()}[name="${CSS.escape(name)}"]`;
                } else if (ariaLabel) {
                    selector = `${el.tagName.toLowerCase()}[aria-label="${CSS.escape(ariaLabel)}"]`;
                } else if (placeholder) {
                    selector = `${el.tagName.toLowerCase()}[placeholder="${CSS.escape(placeholder)}"]`;
                } else {
                    selector = `${el.tagName.toLowerCase()}:nth-of-type(${i + 1})`;
                }

                candidates.push({
                    index: i,
                    tagName: el.tagName.toLowerCase(),
                    score: score,
                    selector: selector,
                    id: id,
                    name: name,
                    placeholder: placeholder,
                    ariaLabel: ariaLabel,
                    type: type,
                    role: role,
                    rect: { width: rect.width, height: rect.height }
                });
            }

            candidates.sort((a, b) => b.score - a.score);
            return candidates;
        }
        """
        try:
            candidates = page.evaluate(js_rank_script)
            return candidates or []
        except Exception as exc:
            logger.warning("SEARCH_CONTROL_DISCOVERY_EXCEPTION: %s", exc)
            return []

    def _find_associated_submit_button(self, page: Page, input_info: dict[str, Any]) -> str | None:
        """Locate submit button or search icon associated with a search input."""
        js_submit_script = """
        (inputSelector) => {
            const inputEl = inputSelector ? document.querySelector(inputSelector) : null;
            let container = inputEl ? inputEl.closest('form, div, header, nav, section') : document;
            if (!container) container = document;

            const buttons = Array.from(container.querySelectorAll('button, input[type="submit"], [role="button"], a'));
            let bestBtn = null;
            let maxScore = 0;

            for (const btn of buttons) {
                if (btn.disabled) continue;
                const rect = btn.getBoundingClientRect();
                const style = window.getComputedStyle(btn);
                if (rect.width < 10 || rect.height < 10 || style.display === 'none' || style.visibility === 'hidden') continue;

                let score = 0;
                const type = (btn.getAttribute('type') || '').toLowerCase();
                const ariaLabel = (btn.getAttribute('aria-label') || '').toLowerCase();
                const title = (btn.getAttribute('title') || '').toLowerCase();
                const text = (btn.textContent || '').trim().toLowerCase();
                const className = (btn.className || '').toString().toLowerCase();

                if (type === 'submit') score += 40;
                if (ariaLabel.includes('search') || ariaLabel.includes('find')) score += 35;
                if (title.includes('search')) score += 30;
                if (text === 'search' || text === 'find' || text.includes('search')) score += 30;
                if (className.includes('search') || className.includes('submit')) score += 20;

                if (btn.querySelector('svg') && (ariaLabel.includes('search') || className.includes('search') || type === 'submit')) {
                    score += 25;
                }

                if (score > maxScore) {
                    maxScore = score;
                    bestBtn = btn;
                }
            }

            if (bestBtn && maxScore >= 20) {
                if (bestBtn.id) return '#' + CSS.escape(bestBtn.id);
                if (bestBtn.getAttribute('aria-label')) return `${bestBtn.tagName.toLowerCase()}[aria-label="${CSS.escape(bestBtn.getAttribute('aria-label'))}"]`;
                if (bestBtn.getAttribute('type') === 'submit') return `${bestBtn.tagName.toLowerCase()}[type="submit"]`;
                return `${bestBtn.tagName.toLowerCase()}`;
            }
            return null;
        }
        """
        try:
            btn_selector = page.evaluate(js_submit_script, input_info.get("selector"))
            return btn_selector
        except Exception:
            return None

    def _verify_search_results(self, page: Page, query: str, initial_url: str) -> dict[str, Any]:
        """Verify that the search actually executed using site-independent signals."""
        current_url = page.url
        title = page.title()
        url_lower = current_url.lower()
        title_lower = title.lower()
        query_clean = query.strip().lower()
        query_words = [w for w in query_clean.split() if len(w) > 2]

        signals = []

        url_query_indicators = ["search", "results", "q=", "query=", "k=", "search_query=", "kw=", "term="]
        if any(ind in url_lower for ind in url_query_indicators) or any(w in url_lower for w in query_words):
            signals.append("URL contains search query or search path")

        if query_clean in title_lower or any(w in title_lower for w in query_words):
            signals.append("Page title matches search query")

        try:
            results_container_count = page.locator(
                ".results, #results, [data-testid*='result'], article, li.result, ytd-video-renderer, .search-results, table.search, .g, div.search-result"
            ).count()
            if results_container_count > 0:
                signals.append(f"Found {results_container_count} search result elements")
        except Exception:
            pass

        try:
            body_text = page.inner_text("body", timeout=1500).lower()
            if query_clean in body_text or any(w in body_text for w in query_words):
                signals.append("Page body text contains query keywords")
            result_phrases = ["results for", "showing results", "found ", "search results"]
            if any(phrase in body_text for phrase in result_phrases):
                signals.append("Page body contains search result header phrasing")
        except Exception:
            pass

        if current_url != initial_url and current_url != "about:blank":
            signals.append("URL navigation occurred after search submission")

        verified = len(signals) >= 1
        return {
            "verified": verified,
            "signals": signals,
            "url": current_url,
            "title": title,
            "query": query,
        }

    def search_website(self, query: str, timeout: int | None = None) -> dict[str, Any]:
        if self._is_daemon_mode():
            return self._call_daemon("search_website", {"query": query, "timeout": timeout})

        def _action() -> dict[str, Any]:
            logger.info("[BROWSER] STEP 2 START search_website")
            page = self.ensure_browser()
            initial_url = page.url
            initial_title = page.title()

            # 1. Anti-bot Check
            is_blocked, block_reason = self._detect_anti_bot(initial_url, initial_title, page)
            if is_blocked:
                logger.warning("BROWSER_ERROR search_blocked url=%s reason=%s", initial_url, block_reason)
                return {
                    "url": initial_url,
                    "title": initial_title,
                    "verified": False,
                    "blocked": True,
                    "error_type": "SEARCH_BLOCKED",
                    "message": f"Navigation blocked by anti-bot verification ({block_reason}).",
                }

            # 2. Login Check
            login_req, login_reason = self._detect_login_required(initial_url, initial_title, page)
            if login_req:
                logger.warning("BROWSER_ERROR login_required url=%s reason=%s", initial_url, login_reason)
                return {
                    "url": initial_url,
                    "title": initial_title,
                    "verified": False,
                    "login_required": True,
                    "error_type": "LOGIN_REQUIRED",
                    "message": "Login is required before I can search this website.",
                }

            # 3. Discover Candidate Search Controls
            candidates = self._find_and_rank_search_controls(page)
            best_candidate = candidates[0] if candidates and candidates[0]["score"] > 0 else None

            # Overlay / Toggle Fallback
            if not best_candidate:
                logger.info("SEARCH_INPUT_NOT_FOUND_INITIALLY looking for search toggle overlay buttons")
                overlay_selectors = [
                    "button[aria-label*='search' i]",
                    "a[aria-label*='search' i]",
                    "button:has-text('Search')",
                    "a:has-text('Search')",
                    "[data-action*='search']",
                    ".search-toggle",
                    "#search-button",
                    "header button",
                ]
                toggle_clicked = False
                for sel in overlay_selectors:
                    try:
                        loc = page.locator(sel)
                        if loc.count() > 0 and loc.first.is_visible():
                            loc.first.click(timeout=2000)
                            time.sleep(0.5)
                            toggle_clicked = True
                            break
                    except Exception:
                        continue

                if toggle_clicked:
                    candidates = self._find_and_rank_search_controls(page)
                    best_candidate = candidates[0] if candidates and candidates[0]["score"] > 0 else None

            if not best_candidate:
                logger.warning("NO_SEARCH_CONTROL_FOUND url=%s", initial_url)
                return {
                    "url": initial_url,
                    "title": initial_title,
                    "verified": False,
                    "found": False,
                    "error_type": "NO_SEARCH_CONTROL",
                    "message": "I couldn't find a usable search control on this website.",
                }

            logger.info(
                "SEARCH_CONTROL_SELECTED selector='%s' score=%d placeholder='%s' name='%s'",
                best_candidate["selector"],
                best_candidate["score"],
                best_candidate.get("placeholder", ""),
                best_candidate.get("name", ""),
            )

            # 4. Two-Stage Submission Strategy
            target_selector = best_candidate["selector"]
            raw_loc = page.locator(target_selector)
            input_loc = None
            for idx in range(raw_loc.count()):
                try:
                    cand_loc = raw_loc.nth(idx)
                    if cand_loc.is_visible():
                        input_loc = cand_loc
                        break
                except Exception:
                    continue

            if not input_loc:
                fallback_locs = page.locator("textarea[name='q'], input[type='search'], [role='searchbox'], input[name*='search' i], input[placeholder*='search' i], textarea, input")
                for idx in range(fallback_locs.count()):
                    try:
                        cand_loc = fallback_locs.nth(idx)
                        if not cand_loc.is_visible():
                            continue
                        input_type = (cand_loc.get_attribute("type") or "").lower()
                        if input_type in {"submit", "button", "hidden", "file", "checkbox", "radio", "image", "reset"}:
                            continue
                        input_loc = cand_loc
                        break
                    except Exception:
                        continue

            if not input_loc:
                logger.warning("NO_VISIBLE_SEARCH_INPUT_LOCATOR url=%s", initial_url)
                return {
                    "url": initial_url,
                    "title": initial_title,
                    "verified": False,
                    "found": False,
                    "error_type": "NO_SEARCH_CONTROL",
                    "message": "I couldn't find a usable search control on this website.",
                }

            try:
                input_loc.click(timeout=3000)
                input_loc.fill(query, timeout=3000)
            except Exception as fill_exc:
                logger.warning("FILL_SEARCH_INPUT_FALLBACK: %s", fill_exc)
                input_loc.fill(query)

            # Stage 1: Press Enter
            input_loc.press("Enter")
            logger.info("[BROWSER] SEARCH SUBMITTED query=\"%s\"", query)
            try:
                page.wait_for_load_state("domcontentloaded", timeout=4000)
            except Exception:
                pass
            try:
                page.wait_for_selector("ytd-video-renderer, a[href*='/watch?v='], .result__title a, #search a, a[href]", timeout=5000)
            except Exception:
                pass
            logger.info("[BROWSER] SEARCH RESULTS READY")
            time.sleep(1.0)

            stage1_verify = self._verify_search_results(page, query, initial_url)
            if stage1_verify["verified"]:
                logger.info("STAGE_1_ENTER_SUBMISSION_SUCCESS URL=%s", page.url)
                logger.info("[BROWSER] STEP 2 SUCCESS")
                return {
                    "url": page.url,
                    "title": page.title(),
                    "query": query,
                    "verified": True,
                    "submission_stage": 1,
                    "message": f"Successfully searched for '{query}' on {page.url}.",
                }

            # Stage 2 Fallback: Find & Click Submit Button
            logger.info("STAGE_1_ENTER_DID_NOT_NAVIGATE attempting Stage 2 submit button click fallback")
            submit_btn_selector = self._find_associated_submit_button(page, best_candidate)
            if submit_btn_selector:
                try:
                    btn_loc = page.locator(submit_btn_selector).first
                    if btn_loc.is_visible():
                        btn_loc.click(timeout=3000)
                        try:
                            page.wait_for_load_state("domcontentloaded", timeout=4000)
                        except Exception:
                            pass
                        time.sleep(1.0)
                except Exception as btn_exc:
                    logger.warning("SUBMIT_BUTTON_CLICK_EXCEPTION: %s", btn_exc)

            final_verify = self._verify_search_results(page, query, initial_url)
            if final_verify["verified"]:
                logger.info("SEARCH_VERIFIED_SUCCESS URL=%s title='%s'", page.url, page.title())
                logger.info("[BROWSER] STEP 2 SUCCESS")
                return {
                    "url": page.url,
                    "title": page.title(),
                    "query": query,
                    "verified": True,
                    "submission_stage": 2,
                    "message": f"Successfully searched for '{query}' on {page.url}.",
                }

            logger.warning("SEARCH_VERIFICATION_FAILED url=%s query='%s'", page.url, query)
            return {
                "url": page.url,
                "title": page.title(),
                "query": query,
                "verified": False,
                "error_type": "VERIFICATION_FAILED",
                "message": f"Search submitted, but could not verify results for query '{query}'.",
            }

        return self._with_recovery(_action)

    def open_url(
        self,
        url: str,
        timeout: int | None = None,
        wait_until: str | None = None,
        new_tab: bool = False,
    ) -> dict[str, Any]:
        if self._is_daemon_mode():
            return self._call_daemon("open_url", {"url": url, "timeout": timeout, "wait_until": wait_until, "new_tab": new_tab})

        def _action() -> dict[str, Any]:
            logger.info("[BROWSER] STEP 1 START open_url")
            page = self.ensure_browser()
            target_url = url if url.startswith(("http://", "https://", "file://", "about:")) else f"https://{url}"
            if new_tab:
                new_p = self._context.new_page()  # type: ignore[union-attr]
                pages = [p for p in self._context.pages if not p.is_closed()]  # type: ignore[union-attr]
                self._active_tab_index = len(pages) - 1
                page = new_p

            nav_timeout = timeout or self.settings.browser_timeout
            logger.info("NAVIGATION_STARTED url=%s", target_url)
            response = page.goto(target_url, wait_until="domcontentloaded", timeout=nav_timeout)
            title = page.title()
            current_url = page.url
            status_code = response.status if response else 200

            is_blocked, block_reason = self._detect_anti_bot(current_url, title, page)
            if is_blocked:
                logger.warning("BROWSER_ERROR anti_bot_blocked url=%s reason=%s", current_url, block_reason)
                return {
                    "url": current_url,
                    "title": title,
                    "status_code": status_code,
                    "verified": False,
                    "blocked": True,
                    "error_type": "SEARCH_BLOCKED",
                    "message": f"Navigation blocked by anti-bot verification ({block_reason}).",
                }

            logger.info("NAVIGATION_COMPLETED url=%s title=%s status=%s", current_url, title, status_code)
            logger.info("[BROWSER] STEP 1 SUCCESS")
            base_verified = current_url != "about:blank" and status_code < 400

            window_visible = True
            if not self.settings.browser_headless:
                win_check = self.verify_visible_window()
                window_visible = win_check.get("visible", True)
                if not window_visible:
                    return {
                        "url": current_url,
                        "title": title,
                        "status_code": status_code,
                        "verified": False,
                        "blocked": False,
                        "window_visible": False,
                        "error_type": "VISIBLE_BROWSER_UNAVAILABLE",
                        "message": "Browser navigation succeeded, but the visible browser window is unavailable.",
                    }

            return {
                "url": current_url,
                "title": title,
                "status_code": status_code,
                "verified": base_verified and window_visible,
                "blocked": False,
                "window_visible": window_visible,
            }

        return self._with_recovery(_action)


    def get_current_url(self) -> str:
        if self._is_daemon_mode():
            res = self._call_daemon("get_current_url")
            return res.get("url", "")

        def _action() -> str:
            page = self.ensure_browser()
            return page.url

        return self._with_recovery(_action)

    def get_page_title(self) -> str:
        if self._is_daemon_mode():
            res = self._call_daemon("get_page_title")
            return res.get("title", "")

        def _action() -> str:
            page = self.ensure_browser()
            return page.title()

        return self._with_recovery(_action)

    def read_page(self, max_text: int | None = None) -> dict[str, Any]:
        if self._is_daemon_mode():
            return self._call_daemon("read_page", {"max_text": max_text})

        def _action() -> dict[str, Any]:
            page = self.ensure_browser()
            limit = max_text or self.settings.browser_max_text
            title = page.title()
            url = page.url
            try:
                body_text = page.inner_text("body", timeout=3000)
            except Exception:
                body_text = page.content()

            headings = [h.strip() for h in page.locator("h1, h2, h3").all_inner_texts() if h.strip()][:20]
            links_count = page.locator("a[href]").count()
            interactive_count = page.locator("button, input, select, textarea, a[href]").count()

            truncated_text = body_text[:limit] if body_text else ""
            logger.info("PAGE_READ url=%s text_length=%d", url, len(truncated_text))
            is_blocked, block_reason = self._detect_anti_bot(url, title, page)
            res_data = {
                "title": title,
                "url": url,
                "headings": headings,
                "links_count": links_count,
                "interactive_elements_count": interactive_count,
                "text": truncated_text,
                "is_truncated": len(body_text) > limit if body_text else False,
                "blocked": is_blocked,
            }
            if is_blocked:
                res_data["error_type"] = "SEARCH_BLOCKED"
                res_data["message"] = f"Page content indicates anti-bot verification ({block_reason})."
            return res_data

        return self._with_recovery(_action)

    def _get_locator(self, page: Page, target: str, by: str | None = None) -> Any:
        by_clean = by.lower().strip() if by else None

        if by_clean == "css":
            return page.locator(target)
        if by_clean == "xpath":
            return page.locator(f"xpath={target}")
        if by_clean == "text":
            return page.get_by_text(target)

        # Search field heuristic detection
        if target.lower() in {"search", "search_query", "search input", "search bar", "youtube search"}:
            search_loc = page.locator("input[name='search_query'], input#search, ytd-searchbox input, input[aria-label*='Search'], input[placeholder*='Search'], input[type='search'], input[type='text']")
            if search_loc.count() > 0:
                return search_loc

        # Heuristic search order: CSS -> Text -> Role/Placeholder
        if target.startswith((".", "#", "[")) or ">" in target or " " in target or "," in target:
            loc = page.locator(target)
            if loc.count() > 0:
                return loc

        loc_text = page.get_by_text(target, exact=False)
        if loc_text.count() > 0:
            return loc_text

        loc_role = page.get_by_role("button", name=target)
        if loc_role.count() > 0:
            return loc_role

        loc_link = page.get_by_role("link", name=target)
        if loc_link.count() > 0:
            return loc_link

        loc_placeholder = page.get_by_placeholder(target)
        if loc_placeholder.count() > 0:
            return loc_placeholder

        return page.locator(target)

    def find_element(self, target: str, by: str | None = None) -> dict[str, Any]:
        if self._is_daemon_mode():
            return self._call_daemon("find_element", {"target": target, "by": by})

        def _action() -> dict[str, Any]:
            page = self.ensure_browser()
            locator = self._get_locator(page, target, by)
            count = locator.count()
            return {
                "found": count > 0,
                "count": count,
                "target": target,
                "by": by,
            }

        return self._with_recovery(_action)


    def _find_first_valid_search_result(self, page: Page, index: int = 1) -> dict[str, Any] | None:
        """Locate valid content search result links, returning count and candidate at 1-based index."""
        js_rank_results_script = f"""
        () => {{
            const isYouTube = window.location.hostname.includes('youtube.com');
            const links = Array.from(document.querySelectorAll('a[href]'));

            if (isYouTube) {{
                const videoCandidates = [];
                for (let i = 0; i < links.length; i++) {{
                    const el = links[i];
                    const rawHref = el.getAttribute('href') || '';
                    const href = rawHref.toLowerCase();
                    const text = (el.textContent || '').trim();
                    const rect = el.getBoundingClientRect();
                    const style = window.getComputedStyle(el);

                    if (rect.width < 10 || rect.height < 10 || style.display === 'none' || style.visibility === 'hidden') {{
                        continue;
                    }}
                    if (!text || text.length < 2) {{
                        continue;
                    }}

                    if (href.includes('/shorts/')) continue;
                    if (href.includes('/feed/') || href.includes('/premium') || href === '/' || href.startsWith('/#')) continue;
                    if (href.includes('/@') || href.includes('/channel/') || href.includes('/user/')) continue;

                    const isAd = el.closest('ytd-promoted-video-renderer, ytd-ad-slot-renderer, .badge-style-type-ad, [aria-label*="Sponsored" i], [aria-label*="Ad" i]');
                    if (isAd) continue;

                    const isHeaderNav = el.closest('header, nav, #header, #guide, ytd-guide-renderer, ytd-mini-guide-renderer, ytd-searchbox, #masthead');
                    if (isHeaderNav) continue;

                    if (rawHref.includes('/watch?v=')) {{
                        const fullHref = rawHref.startsWith('http') ? rawHref : 'https://www.youtube.com' + rawHref;
                        if (!videoCandidates.some(c => c.href === fullHref)) {{
                            let selector = '';
                            if (el.id && el.id !== 'thumbnail') {{
                                selector = '#' + CSS.escape(el.id);
                            }} else {{
                                selector = `a[href="${{CSS.escape(rawHref)}}"]:not(#thumbnail)`;
                            }}

                            videoCandidates.push({{
                                selector: selector,
                                href: fullHref,
                                text: text || el.getAttribute('aria-label') || 'YouTube Video Result'
                            }});
                        }}
                    }}
                }}

                const targetIdx = {index - 1};
                const sel = (targetIdx >= 0 && targetIdx < videoCandidates.length) ? videoCandidates[targetIdx] : null;
                return {{
                    count: videoCandidates.length,
                    selected: sel,
                    selector: sel ? sel.selector : '',
                    href: sel ? sel.href : '',
                    text: sel ? sel.text : '',
                    candidates: videoCandidates
                }};
            }}

            const isGoogle = window.location.hostname.includes('google.com');
            const isGitHub = window.location.hostname.includes('github.com');
            const isReddit = window.location.hostname.includes('reddit.com');

            let searchElements = [];
            if (isGoogle) {{
                searchElements = Array.from(document.querySelectorAll('#search div.g a[href], #rso div.g a[href], a[data-ved]'));
            }} else if (isGitHub) {{
                searchElements = Array.from(document.querySelectorAll('div.codesearch-results div.repo-list-item a[href], .repo-list a[href], div[data-testid="results-list"] a[href]'));
            }} else if (isReddit) {{
                searchElements = Array.from(document.querySelectorAll('shreddit-post a[slot="title"], a[data-click-id="body"], a.title'));
            }}
            if (searchElements.length === 0) {{
                searchElements = links;
            }}

            const excludeKw = [
                'google.com/search', 'accounts.google', 'support.google', 'policies.google', 'preferences',
                'javascript:', '#', 'about:', 'login', 'signin', 'sign_in', 'log_in', 'privacy', 'terms',
                'settings', 'help', 'maps.google', 'images.google', 'news.google', 'shopping.google',
                'duckduckgo.com/about', 'duckduckgo.com/privacy', 'duckduckgo.com/feedback', 'duckduckgo.com/html',
                'facebook.com/login', 'twitter.com/login', 'search?', '/search'
            ];

            const candidates = [];
            for (let i = 0; i < searchElements.length; i++) {{
                const el = searchElements[i];
                const rawHref = el.getAttribute('href') || '';
                const href = rawHref.toLowerCase();
                const text = (el.textContent || '').trim();
                const rect = el.getBoundingClientRect();
                const style = window.getComputedStyle(el);

                if (rect.width < 10 || rect.height < 10 || style.display === 'none' || style.visibility === 'hidden') {{
                    continue;
                }}

                const parent = el.closest('header, nav, footer, #header, #footer, #nav, .header, .footer, .nav');
                if (parent) continue;

                if (excludeKw.some(kw => href.includes(kw))) continue;

                if (!text && !el.querySelector('h1, h2, h3, h4, span')) continue;

                const fullHref = rawHref.startsWith('http') ? rawHref : window.location.origin + rawHref;
                if (candidates.some(c => c.href === fullHref)) continue;

                let selector = '';
                if (el.id) {{
                    selector = '#' + CSS.escape(el.id);
                }} else if (el.className) {{
                    const firstClass = el.className.toString().trim().split(/\\s+/)[0];
                    if (firstClass) {{
                        selector = `a.${{CSS.escape(firstClass)}}[href="${{CSS.escape(rawHref)}}"]`;
                    }} else {{
                        selector = `a[href="${{CSS.escape(rawHref)}}"]`;
                    }}
                }} else {{
                    selector = `a[href="${{CSS.escape(rawHref)}}"]`;
                }}

                candidates.push({{
                    selector: selector,
                    href: fullHref,
                    text: text || el.getAttribute('aria-label') || 'Search Result'
                }});
            }}

            const targetIdx = {index - 1};
            const sel = (targetIdx >= 0 && targetIdx < candidates.length) ? candidates[targetIdx] : null;
            return {{
                count: candidates.length,
                selected: sel,
                selector: sel ? sel.selector : '',
                href: sel ? sel.href : '',
                text: sel ? sel.text : '',
                candidates: candidates
            }};
        }}
        """
        try:
            result = page.evaluate(js_rank_results_script)
            return result
        except Exception as exc:
            logger.warning("SEARCH_RESULT_DISCOVERY_EXCEPTION: %s", exc)
            return None

    def click_element(
        self,
        target: str,
        by: str | None = None,
        index: int | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        if self._is_daemon_mode():
            return self._call_daemon("click_element", {"target": target, "by": by, "index": index, "timeout": timeout})

        def _action() -> dict[str, Any]:
            logger.info("[BROWSER] STEP 3 START click_element target=\"%s\" index=%s", target, index)
            page = self.ensure_browser()
            initial_url = page.url
            act_timeout = timeout or self.settings.browser_timeout

            extracted_idx = index if index is not None else extract_result_index(target)
            t_low = target.lower()
            is_css_selector = target.startswith(("#", ".", "[", "//")) or (by in ("css", "xpath", "id"))
            if is_css_selector:
                is_result_target = False
            else:
                is_result_target = (extracted_idx is not None) or any(k in t_low for k in ("result", "search result"))

            if extracted_idx is not None and extracted_idx < 1:
                raise ValueError("[failed] Result index must be 1 or greater.")

            target_idx = extracted_idx or 1

            if is_result_target:
                search_res = self._find_first_valid_search_result(page, index=target_idx)
                count = search_res.get("count", 0) if isinstance(search_res, dict) else 0
                cand = search_res.get("selected") if isinstance(search_res, dict) else None

                if count == 0:
                    if "youtube.com" in page.url.lower():
                        raise ValueError("[failed] No YouTube search results were found.")
                    raise ValueError(f"[failed] No search results were found on page '{page.url}'.")

                if extracted_idx is not None and extracted_idx > count:
                    raise ValueError(f"[failed] Search result {extracted_idx} is not available. Found {count} results.")

                if cand and cand.get("selector"):
                    logger.info("SEARCH_RESULTS_FOUND count=%d", count)
                    logger.info("SEARCH_RESULT_SELECTED index=%d title=\"%s\"", target_idx, cand.get("text", ""))
                    locator = page.locator(cand["selector"])
                else:
                    if extracted_idx is not None:
                        raise ValueError(f"[failed] Search result {extracted_idx} is not available. Found {count} results.")
                    locator = self._get_locator(page, target, by)
            else:
                locator = self._get_locator(page, target, by)

            count_loc = locator.count()
            if count_loc == 0:
                if is_result_target:
                    raise ValueError(f"[failed] Search result {target_idx} is not available. Found 0 results on page '{page.url}'.")
                else:
                    raise ValueError(f"No element matching target '{target}' (by={by}) found on page.")

            try:
                locator.first.click(timeout=act_timeout)
                logger.info("ELEMENT_CLICKED target=%s", target)
                if is_result_target:
                    logger.info("SEARCH_RESULT_CLICKED index=%d", target_idx)
            except Exception as exc:
                time.sleep(0.5)
                if page.url == initial_url:
                    try:
                        logger.info("RETRYING_CLICK_AFTER_DOM_CHANGE target=%s", target)
                        page = self.ensure_browser()
                        if is_result_target:
                            search_res = self._find_first_valid_search_result(page, index=target_idx)
                            cand = search_res.get("selected") if isinstance(search_res, dict) else None
                            if cand and cand.get("selector"):
                                locator = page.locator(cand["selector"])
                        locator.first.click(timeout=act_timeout)
                    except Exception as retry_exc:
                        if page.url != initial_url:
                            logger.info("CLICK_NAVIGATION_RECOVERY initial_url=%s current_url=%s", initial_url, page.url)
                            return {
                                "target": target,
                                "clicked": True,
                                "navigated": True,
                                "current_url": page.url,
                                "title": page.title(),
                                "message": f"[completed] Opened result {target_idx}: {page.title()}"
                            }
                        raise retry_exc
                elif page.url != initial_url:
                    logger.info("CLICK_NAVIGATION_RECOVERY initial_url=%s current_url=%s", initial_url, page.url)
                    return {
                        "target": target,
                        "clicked": True,
                        "navigated": True,
                        "current_url": page.url,
                        "title": page.title(),
                        "message": f"[completed] Opened result {target_idx}: {page.title()}"
                    }
                else:
                    raise exc

            try:
                page.wait_for_load_state("domcontentloaded", timeout=4000)
            except Exception:
                pass
            time.sleep(0.05)
            logger.info("[BROWSER] CLICK SUCCESS url=\"%s\"", page.url)
            res_title = page.title()
            return {
                "target": target,
                "clicked": True,
                "selected_index": target_idx,
                "current_url": page.url,
                "title": res_title,
                "message": f"[completed] Opened result {target_idx}: {res_title}"
            }

        return self._with_recovery(_action)

    def type_text(
        self,
        target: str,
        text: str,
        by: str | None = None,
        press_enter: bool = True,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        if self._is_daemon_mode():
            return self._call_daemon("type_text", {"target": target, "text": text, "by": by, "press_enter": press_enter, "timeout": timeout})

        def _action() -> dict[str, Any]:
            page = self.ensure_browser()
            act_timeout = timeout or self.settings.browser_timeout
            locator = self._get_locator(page, target, by)

            count = locator.count()
            if count == 0:
                raise ValueError(f"No element matching target '{target}' (by={by}) found on page to type into.")

            target_el = locator.first
            target_el.fill(text, timeout=act_timeout)
            if press_enter:
                target_el.press("Enter", timeout=act_timeout)
                try:
                    page.wait_for_load_state("domcontentloaded", timeout=2000)
                except Exception:
                    pass
                time.sleep(0.05)

            logger.info("TEXT_TYPED target=%s length=%d press_enter=%s", target, len(text), press_enter)
            return {
                "target": target,
                "text": text,
                "value": text,
                "press_enter": press_enter,
                "current_url": page.url,
                "title": page.title(),
            }

        return self._with_recovery(_action)

    def press_key(self, key: str) -> dict[str, Any]:
        if self._is_daemon_mode():
            return self._call_daemon("press_key", {"key": key})

        def _action() -> dict[str, Any]:
            page = self.ensure_browser()
            page.keyboard.press(key)
            time.sleep(0.05)
            return {
                "key": key,
                "current_url": page.url,
                "title": page.title(),
            }

        return self._with_recovery(_action)

    def scroll_page(self, direction: str = "down", amount: int = 200) -> dict[str, Any]:
        if self._is_daemon_mode():
            return self._call_daemon("scroll_page", {"direction": direction, "amount": amount})

        def _action() -> dict[str, Any]:
            page = self.ensure_browser()
            delta_y = amount if direction.lower() == "down" else -amount
            page.mouse.wheel(0, delta_y)
            time.sleep(0.05)
            return {
                "direction": direction,
                "amount": amount,
                "current_url": page.url,
                "title": page.title(),
            }

        return self._with_recovery(_action)

    def extract_links(self, limit: int = 100) -> list[dict[str, str]]:
        if self._is_daemon_mode():
            res = self._call_daemon("extract_links", {"limit": limit})
            return res.get("links", []) if isinstance(res, dict) else res

        def _action() -> list[dict[str, str]]:
            page = self.ensure_browser()
            elements = page.locator("a[href]").all()
            links = []
            for el in elements[:limit]:
                try:
                    href = el.get_attribute("href")
                    text = el.inner_text().strip()
                    if href and not href.startswith("javascript:"):
                        links.append({"text": text, "url": href})
                except Exception:
                    continue
            return links

        return self._with_recovery(_action)

    def take_screenshot(
        self,
        filename: str | None = None,
        path: str | Path | None = None,
    ) -> Path:
        if self._is_daemon_mode():
            res = self._call_daemon("take_screenshot", {"filename": filename, "path": str(path) if path else None})
            return Path(res["path"])

        def _action() -> Path:
            page = self.ensure_browser()
            out_dir = self.settings.browser_screenshots_dir.resolve()
            out_dir.mkdir(parents=True, exist_ok=True)
            if filename:
                out_path = out_dir / filename
            elif path:
                out_path = Path(path).resolve()
            else:
                out_path = out_dir / f"screenshot_{datetime.now(UTC).strftime('%Y%m%d_%H%M%S')}_{uuid4().hex[:6]}.png"

            out_path.parent.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=str(out_path), full_page=False)
            logger.info("SCREENSHOT_TAKEN path=%s", out_path)
            return out_path

        return self._with_recovery(_action)

    def go_back(self) -> dict[str, Any]:
        if self._is_daemon_mode():
            return self._call_daemon("go_back")

        def _action() -> dict[str, Any]:
            page = self.ensure_browser()
            page.go_back(wait_until="domcontentloaded")
            return {"current_url": page.url, "title": page.title()}

        return self._with_recovery(_action)

    def go_forward(self) -> dict[str, Any]:
        if self._is_daemon_mode():
            return self._call_daemon("go_forward")

        def _action() -> dict[str, Any]:
            page = self.ensure_browser()
            page.go_forward(wait_until="domcontentloaded")
            return {"current_url": page.url, "title": page.title()}

        return self._with_recovery(_action)

    def refresh_page(self) -> dict[str, Any]:
        if self._is_daemon_mode():
            return self._call_daemon("refresh_page")

        def _action() -> dict[str, Any]:
            page = self.ensure_browser()
            page.reload(wait_until="domcontentloaded")
            return {"current_url": page.url, "title": page.title()}

        return self._with_recovery(_action)

    def list_tabs(self) -> list[dict[str, Any]]:
        if self._is_daemon_mode():
            res = self._call_daemon("list_tabs")
            return res if isinstance(res, list) else res.get("tabs", [])

        def _action() -> list[dict[str, Any]]:
            if not self.is_open or not self._context:
                return []
            tabs = []
            for idx, p in enumerate([p for p in self._context.pages if not p.is_closed()]):
                tabs.append({
                    "index": idx,
                    "url": p.url,
                    "title": p.title(),
                    "is_active": idx == self._active_tab_index,
                })
            return tabs

        return self._with_recovery(_action)

    def switch_tab(self, index: int) -> dict[str, Any]:
        if self._is_daemon_mode():
            return self._call_daemon("switch_tab", {"index": index})

        def _action() -> dict[str, Any]:
            self.ensure_browser()
            pages = [p for p in self._context.pages if not p.is_closed()] if self._context else []
            if index < 0 or index >= len(pages):
                raise IndexError(f"Tab index {index} out of range (total tabs: {len(pages)}).")

            self._active_tab_index = index
            active_page = pages[index]
            active_page.bring_to_front()
            return {
                "current_tab": index,
                "url": active_page.url,
                "current_url": active_page.url,
                "title": active_page.title(),
            }

        return self._with_recovery(_action)

    def open_new_tab(self, url: str | None = None) -> dict[str, Any]:
        if self._is_daemon_mode():
            return self._call_daemon("open_new_tab", {"url": url})

        def _action() -> dict[str, Any]:
            self.ensure_browser()
            new_p = self._context.new_page()  # type: ignore[union-attr]
            pages = [p for p in self._context.pages if not p.is_closed()]  # type: ignore[union-attr]
            self._active_tab_index = len(pages) - 1
            if url:
                target_url = url if url.startswith(("http://", "https://", "file://", "about:")) else f"https://{url}"
                new_p.goto(target_url, wait_until="domcontentloaded")
            return {
                "current_tab": self._active_tab_index,
                "tabs_count": len(pages),
                "total_tabs": len(pages),
                "url": new_p.url,
                "title": new_p.title(),
            }

        return self._with_recovery(_action)

    new_tab = open_new_tab

    def close_tab(self, index: int | None = None) -> dict[str, Any]:
        if self._is_daemon_mode():
            return self._call_daemon("close_tab", {"index": index})

        def _action() -> dict[str, Any]:
            if not self.is_open or not self._context:
                return {"closed": False, "message": "Browser was not open."}

            pages = [p for p in self._context.pages if not p.is_closed()]
            if not pages:
                return {"closed": False, "message": "No open tabs."}

            target_idx = self._active_tab_index if index is None else index
            if target_idx < 0 or target_idx >= len(pages):
                raise IndexError(f"Tab index {target_idx} out of range.")

            pages[target_idx].close()
            remaining_pages = [p for p in self._context.pages if not p.is_closed()] if self._context else []
            if not remaining_pages:
                self.close_browser(force=True)
                return {"closed": True, "remaining_tabs": 0, "message": "Closed last tab and browser."}

            if self._active_tab_index >= len(remaining_pages):
                self._active_tab_index = len(remaining_pages) - 1

            active_page = remaining_pages[self._active_tab_index]
            return {
                "closed": True,
                "remaining_tabs": len(remaining_pages),
                "current_tab": self._active_tab_index,
                "current_url": active_page.url,
                "title": active_page.title(),
            }

        return self._with_recovery(_action)

    def shutdown(self) -> None:
        self.close_browser(force=True)
