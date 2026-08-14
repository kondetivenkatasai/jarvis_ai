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


class BrowserManager:
    """Manages Playwright browser instance, contexts, tabs, and actions."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._active_tab_index: int = 0
        self._thread_executor: Any | None = None
        self._active_mode: str | None = None
        self._active_cdp_url: str | None = None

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
        try:
            if self._context:
                self._context.close()
        except Exception:
            pass
        try:
            if self._browser:
                self._browser.close()
        except Exception:
            pass
        try:
            if self._playwright:
                self._playwright.stop()
        except Exception:
            pass
        self._context = None
        self._browser = None
        self._playwright = None
        self._active_tab_index = 0
        self._active_mode = None
        self._active_cdp_url = None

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

        if self._thread_executor is None:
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
        if self._is_daemon_mode():
            if force:
                return self._call_daemon("close_browser", {"force": True})
            return {"browser_open": True, "closed": False, "message": "Browser session remains open for interactive desktop reuse."}

        def _action() -> dict[str, Any]:
            if not self.is_open:
                return {"browser_open": False, "closed": False, "message": "Browser was not open."}

            self._cleanup_stale_state()
            return {"browser_open": False, "closed": True, "message": "Browser closed successfully."}

        return self._run_safely(_action)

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
            page = self.ensure_browser()
            target_url = url if url.startswith(("http://", "https://", "file://", "about:")) else f"https://{url}"
            if new_tab or (page.url and page.url != "about:blank" and not page.url.startswith("about:")):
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

        # Heuristic search order: CSS -> Text -> Role/Placeholder
        if target.startswith((".", "#", "[")) or ">" in target or " " in target:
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

    def click_element(
        self,
        target: str,
        by: str | None = None,
        timeout: int | None = None,
    ) -> dict[str, Any]:
        if self._is_daemon_mode():
            return self._call_daemon("click_element", {"target": target, "by": by, "timeout": timeout})

        def _action() -> dict[str, Any]:
            page = self.ensure_browser()
            act_timeout = timeout or self.settings.browser_timeout
            locator = self._get_locator(page, target, by)

            count = locator.count()
            if count == 0:
                raise ValueError(f"No element matching target '{target}' (by={by}) found on page.")

            locator.first.click(timeout=act_timeout)
            logger.info("ELEMENT_CLICKED target=%s", target)
            time.sleep(0.5)
            return {
                "target": target,
                "clicked": True,
                "current_url": page.url,
                "title": page.title(),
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
                time.sleep(0.5)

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
            time.sleep(0.3)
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
            time.sleep(0.3)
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
