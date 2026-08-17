from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from jarvis.browser.manager import BrowserManager
from jarvis.domain.models import PermissionLevel, ToolResult
from jarvis.tools.base import Tool


class EmptyInput(BaseModel):
    pass


class OpenBrowserInput(BaseModel):
    headless: bool | None = None


class OpenUrlInput(BaseModel):
    url: str = Field(min_length=1, max_length=2000)
    timeout_seconds: int | None = Field(default=None, ge=1, le=120)


class ReadPageInput(BaseModel):
    max_text: int | None = Field(default=None, ge=100, le=100000)


class FindElementInput(BaseModel):
    target: str = Field(min_length=1, max_length=500)
    by: str | None = Field(default=None, description="role, text, label, placeholder, css")


class ClickElementInput(BaseModel):
    target: str = Field(min_length=1, max_length=500)
    by: str | None = Field(default=None, description="role, text, label, placeholder, css")
    index: int | None = Field(default=None, description="1-based index of search result or matching element")


class TypeTextInput(BaseModel):
    target: str = Field(min_length=1, max_length=500)
    text: str = Field(max_length=5000)
    by: str | None = Field(default=None, description="role, text, label, placeholder, css")
    press_enter: bool = False


class PressKeyInput(BaseModel):
    key: str = Field(min_length=1, max_length=50)


class ScrollPageInput(BaseModel):
    direction: str = Field(default="down")
    amount: int = Field(default=500, ge=10, le=5000)


class TakeScreenshotInput(BaseModel):
    filename: str | None = Field(default=None, max_length=200)


class ExtractLinksInput(BaseModel):
    limit: int = Field(default=50, ge=1, le=500)


class SwitchTabInput(BaseModel):
    index: int = Field(ge=0, le=100)


class OpenNewTabInput(BaseModel):
    url: str | None = Field(default=None, max_length=2000)


class CloseTabInput(BaseModel):
    index: int | None = Field(default=None, ge=0, le=100)


class SearchWebsiteInput(BaseModel):
    query: str = Field(min_length=1, max_length=500, description="The search query to enter into the website's search engine.")


class BaseBrowserTool(Tool[Any]):
    def __init__(self, manager: BrowserManager) -> None:
        self.manager = manager


class OpenBrowserTool(BaseBrowserTool):
    name = "open_browser"
    description = "Start or verify a Playwright browser session."
    input_model = OpenBrowserInput
    permission_level = PermissionLevel.SAFE

    def execute(self, arguments: OpenBrowserInput) -> ToolResult:
        try:
            state = self.manager.open_browser(headless=arguments.headless)
            return ToolResult(
                success=state["browser_open"],
                content=f"Browser opened. Current title: '{state['title']}'. URL: {state['current_url']}",
                data=state,
                error_code=None if state["browser_open"] else "launch_failed",
            )
        except Exception as exc:
            return ToolResult(
                success=False,
                content="Could not open browser.",
                error_code="launch_failed",
                data={"error_type": "BROWSER_LAUNCH_FAILURE", "message": str(exc)},
            )


class CloseBrowserInput(BaseModel):
    force: bool = True


class CloseBrowserTool(BaseBrowserTool):
    name = "close_browser"
    description = "Close the current browser session and terminate browser windows."
    input_model = CloseBrowserInput
    permission_level = PermissionLevel.SAFE
    aliases = ["close_all_browser_tabs", "close_browser_tabs"]

    def execute(self, arguments: CloseBrowserInput) -> ToolResult:
        try:
            result = self.manager.close_browser(force=arguments.force)
            return ToolResult(success=True, content="Browser closed.", data=result)
        except Exception as exc:
            return ToolResult(
                success=False,
                content="Could not close browser.",
                error_code="close_failed",
                data={"error_type": "BROWSER_ERROR", "message": str(exc)},
            )


KNOWN_WEBSITES = {
    "google": "https://www.google.com",
    "google.com": "https://www.google.com",
    "youtube": "https://www.youtube.com",
    "youtube.com": "https://www.youtube.com",
    "github": "https://github.com",
    "github.com": "https://github.com",
    "reddit": "https://www.reddit.com",
    "reddit.com": "https://www.reddit.com",
    "wikipedia": "https://www.wikipedia.org",
    "wikipedia.org": "https://www.wikipedia.org",
    "amazon": "https://www.amazon.com",
    "amazon.com": "https://www.amazon.com",
    "linkedin": "https://www.linkedin.com",
    "linkedin.com": "https://www.linkedin.com",
    "x": "https://x.com",
    "twitter": "https://x.com",
    "facebook": "https://www.facebook.com",
    "facebook.com": "https://www.facebook.com",
    "instagram":"https://www.instagram.com/",
    "instagram.com": "https://www.instagram.com",
    "duckduckgo": "https://duckduckgo.com",
    "duckduckgo.com": "https://duckduckgo.com",
    "prepmap": "https://prep-map.vercel.app/",
    "verisight": "https://verisight-ai-gilt.vercel.app/",
    "spotify": "https://open.spotify.com",
    "spotify.com": "https://open.spotify.com",
    "gmail": "https://mail.google.com",
    "gmail.com": "https://mail.google.com",
    "vercel": "https://vercel.com",
    "vercel.com": "https://vercel.com",
    "nykaa":     "https://www.nykaa.com",
    "nykaa.com": "https://www.nykaa.com",
    "flipkart": "https://www.flipkart.com",
    "flipkart.com": "https://www.flipkart.com",
    "whatsapp":"https://web.whatsapp.com/",
    "whatsapp.com":"https://web.whatsapp.com/", 
}


def is_valid_url_argument(value: str) -> bool:
    """Validate that a URL string is a legitimate domain/URL and not a natural language command sentence."""
    if not value or not isinstance(value, str):
        return False
    clean = value.strip()
    lowered = clean.lower()

    command_phrases = [
        "open chrome", "open browser", "launch chrome", "launch browser", "click ", "search ",
        "search for ", "then ", "first result", "second result", "third result", "1st result",
        "2nd result", "3rd result", "and click", "and search", "navigate to"
    ]
    if any(phrase in lowered for phrase in command_phrases):
        return False

    if lowered.startswith(("file://", "about:")):
        return True

    host = clean.split("?")[0].replace("http://", "").replace("https://", "").split("/")[0]
    if " " in host or not host:
        return False

    if lowered.startswith(("http://", "https://", "www.")):
        return True

    if host.lower() in KNOWN_WEBSITES or lowered in KNOWN_WEBSITES:
        return True

    tld_suffixes = (".com", ".org", ".net", ".io", ".dev", ".app", ".html", ".gov", ".edu", ".co", ".in", ".uk")
    return any(host.lower().endswith(ext) for ext in tld_suffixes) or ("." in host and not host.lower().endswith(".exe"))


def normalize_url(target: str) -> str | None:
    """Normalize domain/URL target into a valid https:// URL, or return None if invalid command text."""
    if not is_valid_url_argument(target):
        return None
    clean = target.strip()
    lowered = clean.lower()
    if lowered.startswith(("http://", "https://", "file://", "about:")):
        return clean
    if lowered.startswith("www."):
        return f"https://{clean}"
    if lowered in KNOWN_WEBSITES:
        return KNOWN_WEBSITES[lowered]
    clean_host = lowered.split("/")[0]
    if clean_host in KNOWN_WEBSITES:
        return KNOWN_WEBSITES[clean_host]
    tld_suffixes = (".com", ".org", ".net", ".io", ".dev", ".app", ".gov", ".edu", ".co", ".in", ".uk")
    if any(lowered.endswith(ext) for ext in tld_suffixes) or "." in lowered:
        return f"https://{clean}"
    return None


class OpenUrlTool(BaseBrowserTool):
    name = "open_url"
    description = "Navigate browser to a URL and verify completion."
    input_model = OpenUrlInput
    permission_level = PermissionLevel.SAFE

    def execute(self, arguments: OpenUrlInput) -> ToolResult:
        url = arguments.url.strip()
        if not is_valid_url_argument(url):
            return ToolResult(
                success=False,
                content=f"INVALID_URL_ARGUMENT: Provided URL '{arguments.url}' contains natural language command text instead of a valid URL.",
                error_code="INVALID_URL_ARGUMENT",
                data={"error_type": "INVALID_URL_ARGUMENT", "url": arguments.url},
            )
        try:
            timeout_ms = arguments.timeout_seconds * 1000 if arguments.timeout_seconds else None
            res = self.manager.open_url(url, timeout=timeout_ms)
            if res.get("blocked"):
                return ToolResult(
                    success=False,
                    content=res.get("message", "Navigation blocked by anti-bot protection."),
                    error_code="SEARCH_BLOCKED",
                    data={"error_type": "SEARCH_BLOCKED", "url": res["url"], "title": res["title"]},
                )
            if res.get("error_type") == "VISIBLE_BROWSER_UNAVAILABLE":
                return ToolResult(
                    success=False,
                    content=res.get("message", "Browser navigation succeeded, but the visible browser window is unavailable."),
                    error_code="visible_browser_unavailable",
                    data=res,
                )
            verified = res["verified"]

            return ToolResult(
                success=verified,
                content=f"Navigated to {res['url']} (Title: '{res['title']}', Status: {res['status_code']})." if verified else f"Failed to navigate to {arguments.url}.",
                data=res,
                error_code=None if verified else "navigation_failed",
            )
        except Exception as exc:
            return ToolResult(
                success=False,
                content=f"Could not open URL {arguments.url}.",
                error_code="navigation_failed",
                data={"error_type": "NAVIGATION_FAILURE", "message": str(exc)},
            )


class GetCurrentUrlTool(BaseBrowserTool):
    name = "get_current_url"
    description = "Get the current browser page URL."
    input_model = EmptyInput
    permission_level = PermissionLevel.READ_ONLY

    def execute(self, arguments: EmptyInput) -> ToolResult:
        try:
            url = self.manager.get_current_url()
            return ToolResult(success=True, content=url, data={"url": url})
        except Exception as exc:
            return ToolResult(
                success=False,
                content="Could not get current URL.",
                error_code="browser_error",
                data={"error_type": "BROWSER_ERROR", "message": str(exc)},
            )


class GetPageTitleTool(BaseBrowserTool):
    name = "get_page_title"
    description = "Get the current browser page title."
    input_model = EmptyInput
    permission_level = PermissionLevel.READ_ONLY

    def execute(self, arguments: EmptyInput) -> ToolResult:
        try:
            title = self.manager.get_page_title()
            return ToolResult(success=True, content=title, data={"title": title})
        except Exception as exc:
            return ToolResult(
                success=False,
                content="Could not get page title.",
                error_code="browser_error",
                data={"error_type": "BROWSER_ERROR", "message": str(exc)},
            )


class ReadPageTool(BaseBrowserTool):
    name = "read_page"
    description = "Extract readable content, headings, and metadata from the current page."
    input_model = ReadPageInput
    permission_level = PermissionLevel.READ_ONLY

    def execute(self, arguments: ReadPageInput) -> ToolResult:
        try:
            res = self.manager.read_page(max_text=arguments.max_text)
            summary = f"Title: '{res['title']}' | URL: {res['url']}\n\n{res['text']}"
            return ToolResult(success=True, content=summary, data=res)
        except Exception as exc:
            return ToolResult(
                success=False,
                content="Could not read page content.",
                error_code="read_failed",
                data={"error_type": "READ_PAGE_FAILURE", "message": str(exc)},
            )


class FindElementTool(BaseBrowserTool):
    name = "find_element"
    description = "Locate an element on the current page using text, role, label, or CSS selector."
    input_model = FindElementInput
    permission_level = PermissionLevel.READ_ONLY

    def execute(self, arguments: FindElementInput) -> ToolResult:
        try:
            res = self.manager.find_element(arguments.target, by=arguments.by)
            content = f"Found {res['count']} matching elements for '{arguments.target}'." if res['found'] else f"Element '{arguments.target}' not found."
            return ToolResult(
                success=res["found"],
                content=content,
                data=res,
                error_code=None if res["found"] else "element_not_found",
            )
        except Exception as exc:
            return ToolResult(
                success=False,
                content=f"Error finding element '{arguments.target}'.",
                error_code="element_not_found",
                data={"error_type": "ELEMENT_NOT_FOUND", "message": str(exc)},
            )


class ClickElementTool(BaseBrowserTool):
    name = "click_element"
    description = "Click a visible interactive element on the page."
    input_model = ClickElementInput
    permission_level = PermissionLevel.SAFE

    def permission_for(self, arguments: ClickElementInput) -> PermissionLevel:
        lowered = f"{arguments.target} {arguments.by or ''}".lower()
        high_risk_keywords = ("delete account", "buy now", "pay now", "confirm purchase", "wire transfer", "checkout")
        confirm_keywords = ("submit", "publish", "delete", "send", "buy", "pay", "order", "purchase")
        if any(k in lowered for k in high_risk_keywords):
            return PermissionLevel.HIGH_RISK
        if any(k in lowered for k in confirm_keywords):
            return PermissionLevel.CONFIRMATION_REQUIRED
        return PermissionLevel.SAFE

    def execute(self, arguments: ClickElementInput) -> ToolResult:
        try:
            res = self.manager.click_element(arguments.target, by=arguments.by, index=arguments.index)
            content_msg = res.get("message") or f"Clicked '{arguments.target}'. Current URL: {res['current_url']}"
            return ToolResult(
                success=True,
                content=content_msg,
                data=res,
            )
        except Exception as exc:
            err_msg = str(exc)
            return ToolResult(
                success=False,
                content=err_msg if err_msg.startswith("[failed]") else f"Could not click element '{arguments.target}': {err_msg}",
                error_code="click_failed",
                data={"error_type": "CLICK_FAILURE", "message": err_msg},
            )


class TypeTextTool(BaseBrowserTool):
    name = "type_text"
    description = "Type text into an input field or text area."
    input_model = TypeTextInput
    permission_level = PermissionLevel.SAFE

    def permission_for(self, arguments: TypeTextInput) -> PermissionLevel:
        lowered = f"{arguments.target} {arguments.text}".lower()
        if any(k in lowered for k in ("password", "credit card", "ssn", "cvv", "secret")):
            return PermissionLevel.HIGH_RISK
        return PermissionLevel.SAFE

    def execute(self, arguments: TypeTextInput) -> ToolResult:
        try:
            res = self.manager.type_text(
                arguments.target, arguments.text, by=arguments.by, press_enter=arguments.press_enter
            )
            return ToolResult(
                success=True,
                content=f"Entered text into '{arguments.target}'. Verified value: '{res['value']}'",
                data=res,
            )
        except Exception as exc:
            return ToolResult(
                success=False,
                content=f"Could not type into element '{arguments.target}'.",
                error_code="type_failed",
                data={"error_type": "TYPE_FAILURE", "message": str(exc)},
            )


class PressKeyTool(BaseBrowserTool):
    name = "press_key"
    description = "Press a keyboard key in the browser (e.g., Enter, Escape, Tab)."
    input_model = PressKeyInput
    permission_level = PermissionLevel.SAFE

    def execute(self, arguments: PressKeyInput) -> ToolResult:
        try:
            res = self.manager.press_key(arguments.key)
            return ToolResult(success=True, content=f"Pressed key '{arguments.key}'.", data=res)
        except Exception as exc:
            return ToolResult(
                success=False,
                content=f"Could not press key '{arguments.key}'.",
                error_code="key_failed",
                data={"error_type": "KEY_PRESS_FAILURE", "message": str(exc)},
            )


class GoBackTool(BaseBrowserTool):
    name = "go_back"
    description = "Navigate back in browser history."
    input_model = EmptyInput
    permission_level = PermissionLevel.SAFE

    def execute(self, arguments: EmptyInput) -> ToolResult:
        try:
            res = self.manager.go_back()
            return ToolResult(success=True, content=f"Navigated back to {res['current_url']}", data=res)
        except Exception as exc:
            return ToolResult(
                success=False,
                content="Could not navigate back.",
                error_code="navigation_failed",
                data={"error_type": "NAVIGATION_FAILURE", "message": str(exc)},
            )


class GoForwardTool(BaseBrowserTool):
    name = "go_forward"
    description = "Navigate forward in browser history."
    input_model = EmptyInput
    permission_level = PermissionLevel.SAFE

    def execute(self, arguments: EmptyInput) -> ToolResult:
        try:
            res = self.manager.go_forward()
            return ToolResult(success=True, content=f"Navigated forward to {res['current_url']}", data=res)
        except Exception as exc:
            return ToolResult(
                success=False,
                content="Could not navigate forward.",
                error_code="navigation_failed",
                data={"error_type": "NAVIGATION_FAILURE", "message": str(exc)},
            )


class RefreshPageTool(BaseBrowserTool):
    name = "refresh_page"
    description = "Reload the current browser page."
    input_model = EmptyInput
    permission_level = PermissionLevel.SAFE

    def execute(self, arguments: EmptyInput) -> ToolResult:
        try:
            res = self.manager.refresh_page()
            return ToolResult(success=True, content=f"Refreshed page {res['current_url']}", data=res)
        except Exception as exc:
            return ToolResult(
                success=False,
                content="Could not refresh page.",
                error_code="navigation_failed",
                data={"error_type": "NAVIGATION_FAILURE", "message": str(exc)},
            )


class ScrollPageTool(BaseBrowserTool):
    name = "scroll_page"
    description = "Scroll current page up or down."
    input_model = ScrollPageInput
    permission_level = PermissionLevel.SAFE

    def execute(self, arguments: ScrollPageInput) -> ToolResult:
        try:
            res = self.manager.scroll_page(direction=arguments.direction, amount=arguments.amount)
            return ToolResult(
                success=True,
                content=f"Scrolled page {arguments.direction} by {arguments.amount}px.",
                data=res,
            )
        except Exception as exc:
            return ToolResult(
                success=False,
                content="Could not scroll page.",
                error_code="scroll_failed",
                data={"error_type": "SCROLL_FAILURE", "message": str(exc)},
            )


class TakePageScreenshotTool(BaseBrowserTool):
    name = "take_page_screenshot"
    description = "Take a screenshot of the current page and save it to data/screenshots/."
    input_model = TakeScreenshotInput
    permission_level = PermissionLevel.SAFE

    def execute(self, arguments: TakeScreenshotInput) -> ToolResult:
        try:
            filepath = self.manager.take_screenshot(filename=arguments.filename)
            return ToolResult(
                success=True,
                content=f"Saved page screenshot to {filepath}.",
                data={"path": str(filepath), "filename": filepath.name},
            )
        except Exception as exc:
            return ToolResult(
                success=False,
                content="Could not take page screenshot.",
                error_code="screenshot_failed",
                data={"error_type": "SCREENSHOT_FAILURE", "message": str(exc)},
            )


class ExtractLinksTool(BaseBrowserTool):
    name = "extract_links"
    description = "Extract hyperlinked URLs and link text from the current page."
    input_model = ExtractLinksInput
    permission_level = PermissionLevel.READ_ONLY

    def execute(self, arguments: ExtractLinksInput) -> ToolResult:
        try:
            links = self.manager.extract_links(limit=arguments.limit)
            formatted = "\n".join(f"- {link['text']}: {link['url']}" for link in links) or "No links found."
            return ToolResult(
                success=True,
                content=f"Extracted {len(links)} links:\n{formatted}",
                data={"links": links, "count": len(links)},
            )
        except Exception as exc:
            return ToolResult(
                success=False,
                content="Could not extract links.",
                error_code="extract_failed",
                data={"error_type": "EXTRACT_LINKS_FAILURE", "message": str(exc)},
            )


class ListTabsTool(BaseBrowserTool):
    name = "list_tabs"
    description = "List all open browser tabs and identify active tab."
    input_model = EmptyInput
    permission_level = PermissionLevel.READ_ONLY

    def execute(self, arguments: EmptyInput) -> ToolResult:
        try:
            tabs = self.manager.list_tabs()
            formatted = "\n".join(
                f"Tab {t['index']} {'[*]' if t['is_active'] else '[ ]'}: {t['title']} ({t['url']})" for t in tabs
            ) or "No tabs open."
            return ToolResult(success=True, content=formatted, data={"tabs": tabs, "count": len(tabs)})
        except Exception as exc:
            return ToolResult(
                success=False,
                content="Could not list tabs.",
                error_code="tab_failed",
                data={"error_type": "TAB_ERROR", "message": str(exc)},
            )


class SwitchTabTool(BaseBrowserTool):
    name = "switch_tab"
    description = "Switch active focus to a tab index."
    input_model = SwitchTabInput
    permission_level = PermissionLevel.SAFE

    def execute(self, arguments: SwitchTabInput) -> ToolResult:
        try:
            res = self.manager.switch_tab(arguments.index)
            return ToolResult(
                success=True,
                content=f"Switched to tab {arguments.index} ('{res['title']}' - {res['url']}).",
                data=res,
            )
        except Exception as exc:
            return ToolResult(
                success=False,
                content=f"Could not switch to tab {arguments.index}.",
                error_code="tab_failed",
                data={"error_type": "TAB_ERROR", "message": str(exc)},
            )


class OpenNewTabTool(BaseBrowserTool):
    name = "open_new_tab"
    description = "Open a new browser tab and optionally navigate to a URL."
    input_model = OpenNewTabInput
    permission_level = PermissionLevel.SAFE

    def execute(self, arguments: OpenNewTabInput) -> ToolResult:
        try:
            res = self.manager.open_new_tab(url=arguments.url)
            return ToolResult(
                success=True,
                content=f"Opened new tab (Index: {res['current_tab']}, URL: {res['url']}).",
                data=res,
            )
        except Exception as exc:
            return ToolResult(
                success=False,
                content="Could not open new tab.",
                error_code="tab_failed",
                data={"error_type": "TAB_ERROR", "message": str(exc)},
            )


class CloseTabTool(BaseBrowserTool):
    name = "close_tab"
    description = "Close the current active tab or specified tab index."
    input_model = CloseTabInput
    permission_level = PermissionLevel.SAFE

    def execute(self, arguments: CloseTabInput) -> ToolResult:
        try:
            res = self.manager.close_tab(index=arguments.index)
            return ToolResult(success=True, content="Closed tab.", data=res)
        except Exception as exc:
            return ToolResult(
                success=False,
                content="Could not close tab.",
                error_code="tab_failed",
                data={"error_type": "TAB_ERROR", "message": str(exc)},
            )


class SearchWebsiteTool(BaseBrowserTool):
    name = "search_website"
    description = "Search for a query on the currently open website using a generic, semantic search engine."
    input_model = SearchWebsiteInput
    permission_level = PermissionLevel.SAFE
    aliases = ["site_search", "browser_search_website", "search_on_website"]

    def execute(self, arguments: SearchWebsiteInput) -> ToolResult:
        try:
            res = self.manager.search_website(arguments.query)
            if res.get("blocked"):
                return ToolResult(
                    success=False,
                    content=res.get("message", "Search blocked by anti-bot protection."),
                    error_code="SEARCH_BLOCKED",
                    data=res,
                )
            if res.get("login_required"):
                return ToolResult(
                    success=False,
                    content=res.get("message", "Login is required before I can search this website."),
                    error_code="LOGIN_REQUIRED",
                    data=res,
                )
            if res.get("found") is False:
                return ToolResult(
                    success=False,
                    content=res.get("message", "I couldn't find a usable search control on this website."),
                    error_code="NO_SEARCH_CONTROL",
                    data=res,
                )
            if not res.get("verified"):
                return ToolResult(
                    success=False,
                    content=res.get("message", f"Search submitted, but could not verify results for query '{arguments.query}'."),
                    error_code="VERIFICATION_FAILED",
                    data=res,
                )

            return ToolResult(
                success=True,
                content=res.get("message", f"Successfully searched for '{arguments.query}' on {res.get('url')}."),
                data=res,
            )
        except Exception as exc:
            return ToolResult(
                success=False,
                content=f"Could not perform search for '{arguments.query}'.",
                error_code="search_failed",
                data={"error_type": "SEARCH_FAILURE", "message": str(exc)},
            )
