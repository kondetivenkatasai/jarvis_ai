from pathlib import Path

from jarvis.browser.manager import BrowserManager
from jarvis.config import Settings
from jarvis.models.providers import RuleBasedProvider, _resolve_open_target
from jarvis.tools.browser import OpenUrlTool


def test_resolve_open_target_disambiguation() -> None:
    # Websites
    assert _resolve_open_target("Google") == ("url", "https://www.google.com")
    assert _resolve_open_target("google.com") == ("url", "https://www.google.com")
    assert _resolve_open_target("YouTube") == ("url", "https://www.youtube.com")
    assert _resolve_open_target("GitHub") == ("url", "https://github.com")
    assert _resolve_open_target("Reddit") == ("url", "https://www.reddit.com")
    assert _resolve_open_target("https://example.com") == ("url", "https://example.com")
    assert _resolve_open_target("example.com") == ("url", "https://example.com")

    # Applications
    assert _resolve_open_target("Chrome") == ("application", "Chrome")
    assert _resolve_open_target("Google Chrome") == ("application", "Google Chrome")
    assert _resolve_open_target("VS Code") == ("application", "VS Code")
    assert _resolve_open_target("Notepad") == ("application", "Notepad")


def test_rule_based_provider_browser_routing() -> None:
    provider = RuleBasedProvider()
    tools = ["open_url", "open_application", "click_element", "get_page_title"]

    # Google -> open_url
    plan_google = provider.create_plan("Open Google.", tools, [])
    assert len(plan_google.steps) == 1
    assert plan_google.steps[0].tool_name == "open_url"
    assert plan_google.steps[0].arguments["url"] == "https://www.google.com"

    # YouTube -> open_url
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
