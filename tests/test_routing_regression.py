from pathlib import Path

from jarvis.browser.manager import BrowserManager
from jarvis.config import Settings
from jarvis.models.providers import RuleBasedProvider, _resolve_open_target
from jarvis.tools.browser import OpenUrlTool


def test_resolve_open_target_disambiguation() -> None:
    from unittest.mock import MagicMock

    from jarvis.desktop.app_registry import AppRegistry
    mock_reg = MagicMock(spec=AppRegistry)
    mock_reg.resolve_application.side_effect = lambda q: Path("C:/Windows/explorer.exe") if q in ("chrome", "google chrome", "vs code", "notepad") else None

    # Websites
    assert _resolve_open_target("Google", app_registry=mock_reg) == ("url", "https://www.google.com")
    assert _resolve_open_target("google.com", app_registry=mock_reg) == ("url", "https://www.google.com")
    assert _resolve_open_target("YouTube", app_registry=mock_reg) == ("url", "https://www.youtube.com")
    assert _resolve_open_target("GitHub", app_registry=mock_reg) == ("url", "https://github.com")
    assert _resolve_open_target("Reddit", app_registry=mock_reg) == ("url", "https://www.reddit.com")
    assert _resolve_open_target("https://example.com", app_registry=mock_reg) == ("url", "https://example.com")
    assert _resolve_open_target("example.com", app_registry=mock_reg) == ("url", "https://example.com")

    # Applications
    assert _resolve_open_target("Chrome", app_registry=mock_reg) == ("application", "Chrome")
    assert _resolve_open_target("Google Chrome", app_registry=mock_reg) == ("application", "Google Chrome")
    assert _resolve_open_target("VS Code", app_registry=mock_reg) == ("application", "VS Code")
    assert _resolve_open_target("Notepad", app_registry=mock_reg) == ("application", "Notepad")


def test_rule_based_provider_browser_routing() -> None:
    from unittest.mock import MagicMock

    from jarvis.desktop.app_registry import AppRegistry
    mock_reg = MagicMock(spec=AppRegistry)
    mock_reg.resolve_application.side_effect = lambda q: Path("C:/Windows/explorer.exe") if q in ("chrome", "google chrome") else None

    provider = RuleBasedProvider(app_registry=mock_reg)
    tools = ["open_url", "open_application", "click_element", "get_page_title"]

    # Google -> open_url
    plan_google = provider.create_plan("Open Google.", tools, [])
    assert len(plan_google.steps) == 1
    assert plan_google.steps[0].tool_name == "open_url"
    assert plan_google.steps[0].arguments["url"] == "https://www.google.com"

    # YouTube -> open_url (when no desktop app registered)
    plan_yt = provider.create_plan("Open YouTube.", tools, [])
    assert len(plan_yt.steps) == 1
    assert plan_yt.steps[0].tool_name == "open_url"
    assert plan_yt.steps[0].arguments["url"] == "https://www.youtube.com"

    # Chrome -> open_application
    plan_chrome = provider.create_plan("Open Chrome.", tools, [])
    assert len(plan_chrome.steps) == 1
    assert plan_chrome.steps[0].tool_name == "open_application"
    assert plan_chrome.steps[0].arguments["application"] == "Chrome"


def test_multi_step_browser_task_plan() -> None:
    provider = RuleBasedProvider()
    tools = ["open_url", "open_application", "click_element", "get_page_title"]
    cmd = "Open Google, search for Python tutorials, open a relevant result, and tell me the page title."

    plan = provider.create_plan(cmd, tools, [])
    assert len(plan.steps) == 4
    assert plan.steps[0].tool_name == "open_url"
    assert plan.steps[0].arguments["url"] == "https://www.google.com"
    assert plan.steps[1].tool_name == "open_url"
    assert "Python+tutorials" in plan.steps[1].arguments["url"]
    assert plan.steps[2].tool_name == "click_element"
    assert plan.steps[3].tool_name == "get_page_title"


def test_anti_bot_captcha_detection(tmp_path: Path) -> None:
    captcha_html = """<!DOCTYPE html>
<html>
<head><title>Unusual Traffic - CAPTCHA</title></head>
<body>
    <h1>Pardon our Interruption</h1>
    <p>Our systems have detected unusual traffic from your computer network.</p>
    <div id="recaptcha">g-recaptcha</div>
</body>
</html>"""
    html_file = tmp_path / "captcha_page.html"
    html_file.write_text(captcha_html, encoding="utf-8")

    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    try:
        open_url_tool = OpenUrlTool(manager)
        file_url = html_file.as_uri()
        res = open_url_tool.execute(open_url_tool.parse_arguments({"url": file_url}))

        assert res.success is False
        assert res.error_code == "SEARCH_BLOCKED"
        assert res.data["error_type"] == "SEARCH_BLOCKED"
    finally:
        manager.close_browser()


def test_default_headless_config() -> None:
    default_settings = Settings()
    assert default_settings.browser_headless is False
    assert default_settings.browser_persistent is True

    custom_settings = Settings(browser_headless=True, browser_persistent=False)
    assert custom_settings.browser_headless is True
    assert custom_settings.browser_persistent is False


def test_test_mode_browser_cleanup(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True, browser_persistent=False)
    manager = BrowserManager(settings)
    page = manager.ensure_browser()
    assert page is not None
    assert manager.is_open is True
    res = manager.close_browser(force=True)
    assert res["closed"] is True
    assert manager.is_open is False


def test_explicit_close_browser_force(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True, browser_persistent=False)
    manager = BrowserManager(settings)
    manager.ensure_browser()
    res = manager.close_browser(force=True)
    assert res["closed"] is True
    assert res["browser_open"] is False


def test_in_site_search_routing_cases() -> None:
    provider = RuleBasedProvider()
    tools = ["open_url", "open_application", "search_website", "web_search", "read_page"]

    # Case A: Generic Web Search
    plan_a = provider.create_plan("Search the web for React tutorials.", tools, [])
    assert any(s.tool_name in ("open_url", "web_search") for s in plan_a.steps)
    assert not any(s.tool_name == "search_website" for s in plan_a.steps)

    # Case B: Open YouTube and search for React tutorials
    plan_b = provider.create_plan("Open YouTube and search for React tutorials.", tools, [])
    assert any(s.tool_name == "open_url" and "youtube.com" in s.arguments.get("url", "") for s in plan_b.steps)
    assert any(s.tool_name == "search_website" and s.arguments.get("query") == "React tutorials" for s in plan_b.steps)
    assert "duckduckgo" not in str(plan_b.steps)

    # Case C: Open Chrome, go to YouTube, and search for React tutorials
    plan_c = provider.create_plan("Open Chrome, go to YouTube, and search for React tutorials.", tools, [])
    assert any(s.tool_name == "open_application" and s.arguments.get("application") == "Chrome" for s in plan_c.steps)
    assert any(s.tool_name == "open_url" and "youtube.com" in s.arguments.get("url", "") for s in plan_c.steps)
    assert any(s.tool_name == "search_website" and s.arguments.get("query") == "React tutorials" for s in plan_c.steps)
    assert "duckduckgo" not in str(plan_c.steps)

    # Case D: Open GitHub and search for FastAPI
    plan_d = provider.create_plan("Open GitHub and search for FastAPI.", tools, [])
    assert any(s.tool_name == "open_url" and "github.com" in s.arguments.get("url", "") for s in plan_d.steps)
    assert any(s.tool_name == "search_website" and s.arguments.get("query") == "FastAPI" for s in plan_d.steps)
    assert "duckduckgo" not in str(plan_d.steps)

    # Case E: Open Wikipedia and search for artificial intelligence
    plan_e = provider.create_plan("Open Wikipedia and search for artificial intelligence.", tools, [])
    assert any(s.tool_name == "open_url" and "wikipedia.org" in s.arguments.get("url", "") for s in plan_e.steps)
    assert any(s.tool_name == "search_website" and s.arguments.get("query") == "artificial intelligence" for s in plan_e.steps)
    assert "duckduckgo" not in str(plan_e.steps)


def test_windows_path_classification_and_routing() -> None:
    from jarvis.models.providers import RuleBasedProvider, is_windows_path

    # Path Classification Assertions
    assert is_windows_path(r"D:\Jarvis") is True
    assert is_windows_path(r"D:\Jarvis\src") is True
    assert is_windows_path(r"C:\Users\DELL\Desktop") is True
    assert is_windows_path(r"C:\Program Files") is True
    assert is_windows_path(r"\\server\share") is True
    assert is_windows_path(r".\project") is True
    assert is_windows_path(r"..\project") is True
    assert is_windows_path("https://google.com") is False
    assert is_windows_path("Chrome") is False

    provider = RuleBasedProvider()
    tools = ["open_url", "open_application", "open_folder", "search_website"]

    # 1. "Open File Explorer and open D:\Jarvis."
    plan_1 = provider.create_plan(r"Open File Explorer and open D:\Jarvis.", tools, [])
    assert len(plan_1.steps) == 2
    assert plan_1.steps[0].tool_name == "open_application"
    assert plan_1.steps[0].arguments["application"] == "File Explorer"
    assert plan_1.steps[1].tool_name == "open_folder"
    assert plan_1.steps[1].arguments["path"] == r"D:\Jarvis"
    assert "https://" not in str(plan_1.steps)

    # 2. "Open File Explorer and open C:\Users\DELL\Desktop."
    plan_2 = provider.create_plan(r"Open File Explorer and open C:\Users\DELL\Desktop.", tools, [])
    assert any(s.tool_name == "open_folder" and r"C:\Users\DELL\Desktop" in s.arguments.get("path", "") for s in plan_2.steps)

    # 3. "Open Chrome and go to https://github.com."
    plan_3 = provider.create_plan("Open Chrome and go to https://github.com.", tools, [])
    assert any(s.tool_name == "open_application" and s.arguments.get("application") == "Chrome" for s in plan_3.steps)
    assert any(s.tool_name == "open_url" and s.arguments.get("url") == "https://github.com" for s in plan_3.steps)

    # 4. "Open Notepad."
    plan_4 = provider.create_plan("Open Notepad.", tools, [])
    assert len(plan_4.steps) == 1
    assert plan_4.steps[0].tool_name == "open_application"
    assert plan_4.steps[0].arguments["application"] == "Notepad"

    # 5. "Open D:\Jarvis in File Explorer."
    plan_5 = provider.create_plan(r"Open D:\Jarvis in File Explorer.", tools, [])
    assert any(s.tool_name == "open_application" and s.arguments.get("application") == "File Explorer" for s in plan_5.steps)
    assert any(s.tool_name == "open_folder" and s.arguments.get("path") == r"D:\Jarvis" for s in plan_5.steps)


def test_replanning_safety_and_argument_preservation() -> None:
    from jarvis.models.providers import RuleBasedProvider

    provider = RuleBasedProvider()
    tools = ["open_url", "open_application", "open_folder"]

    replan_prompt = (
        r"Task: Open File Explorer and open D:\Jarvis." "\n"
        r"Previous execution history:" "\n"
        r"Step 1: open_application args={'application': 'File Explorer'} -> SUCCESS" "\n"
        r"Step 2: open_folder args={'path': 'D:\\Jarvis'} -> FAILED: folder not focused" "\n"
        r"Execution failed due to: folder not focused"
    )

    revised_plan = provider.create_plan(replan_prompt, tools, [])
    assert any(s.tool_name == "open_folder" and s.arguments.get("path") == r"D:\Jarvis" for s in revised_plan.steps)

    plan_str = str(revised_plan.steps).lower()
    # 7. Replanning must never create https://d:\jarvis
    assert "https://d:" not in plan_str
    assert "https://d%3a" not in plan_str
    # 8. Replanning must never convert D:\Jarvis into an application name
    assert not any(s.tool_name == "open_application" and s.arguments.get("application") == r"D:\Jarvis" for s in revised_plan.steps)

