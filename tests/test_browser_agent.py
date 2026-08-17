from pathlib import Path

import pytest

from jarvis.application.factory import create_runtime
from jarvis.browser.manager import BrowserManager
from jarvis.config import Settings
from jarvis.domain.models import PermissionLevel, TaskState
from jarvis.tools.browser import (
    ClickElementTool,
    CloseTabTool,
    ExtractLinksTool,
    FindElementTool,
    GetCurrentUrlTool,
    GetPageTitleTool,
    ListTabsTool,
    OpenNewTabTool,
    OpenUrlTool,
    ReadPageTool,
    RefreshPageTool,
    ScrollPageTool,
    SwitchTabTool,
    TakePageScreenshotTool,
    TypeTextTool,
)


@pytest.fixture
def local_html_file(tmp_path: Path) -> Path:
    html_content = """<!DOCTYPE html>
<html>
<head>
    <title>Jarvis Local Test Page</title>
</head>
<body>
    <h1>Welcome to Jarvis Browser Test</h1>
    <h2>Subheading Section</h2>
    <p>This is a test paragraph for Jarvis browser agent verification.</p>
    <form id="search-form">
        <label for="search-input">Search Query</label>
        <input type="text" id="search-input" name="q" placeholder="Search Python..." />
        <button type="submit" id="search-button">Submit Search</button>
    </form>
    <div id="result-area"></div>
    <a href="https://example.com/docs">Documentation Link</a>
    <a href="https://example.com/about">About Link</a>
    <script>
        document.getElementById('search-form').addEventListener('submit', function(e) {
            e.preventDefault();
            const val = document.getElementById('search-input').value;
            document.getElementById('result-area').innerText = 'Searched: ' + val;
        });
    </script>
</body>
</html>
"""
    file_path = tmp_path / "test_page.html"
    file_path.write_text(html_content, encoding="utf-8")
    return file_path.resolve()


def test_browser_manager_lifecycle(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    try:
        assert manager.is_open is False
        state = manager.open_browser()
        assert state["browser_open"] is True
        assert manager.is_open is True

        state_check = manager.get_state()
        assert state_check["browser_open"] is True
        assert state_check["tabs"] == 1

        close_res = manager.close_browser()
        assert close_res["closed"] is True
        assert manager.is_open is False
    finally:
        manager.close_browser()


def test_browser_tools_navigation_and_reading(tmp_path: Path, local_html_file: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    try:
        open_url_tool = OpenUrlTool(manager)
        title_tool = GetPageTitleTool(manager)
        url_tool = GetCurrentUrlTool(manager)
        read_tool = ReadPageTool(manager)
        find_tool = FindElementTool(manager)

        file_url = local_html_file.as_uri()
        nav_result = open_url_tool.execute(open_url_tool.parse_arguments({"url": file_url}))
        assert nav_result.success is True
        assert nav_result.data["url"] == file_url
        assert nav_result.data["title"] == "Jarvis Local Test Page"

        title_res = title_tool.execute(title_tool.parse_arguments({}))
        assert title_res.content == "Jarvis Local Test Page"

        url_res = url_tool.execute(url_tool.parse_arguments({}))
        assert url_res.content == file_url

        read_res = read_tool.execute(read_tool.parse_arguments({"max_text": 500}))
        assert read_res.success is True
        assert "Welcome to Jarvis Browser Test" in read_res.content
        assert "Jarvis Local Test Page" in read_res.data["title"]

        find_res = find_tool.execute(find_tool.parse_arguments({"target": "Search Query", "by": "label"}))
        assert find_res.success is True
        assert find_res.data["found"] is True
    finally:
        manager.close_browser()


def test_browser_tools_interaction(tmp_path: Path, local_html_file: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    try:
        file_url = local_html_file.as_uri()
        manager.open_url(file_url)

        type_tool = TypeTextTool(manager)
        click_tool = ClickElementTool(manager)
        extract_tool = ExtractLinksTool(manager)

        type_res = type_tool.execute(type_tool.parse_arguments({"target": "#search-input", "by": "css", "text": "Playwright Testing"}))
        assert type_res.success is True
        assert type_res.data["value"] == "Playwright Testing"

        click_res = click_tool.execute(click_tool.parse_arguments({"target": "#search-button", "by": "css"}))
        assert click_res.success is True

        read_res = manager.read_page()
        assert "Searched: Playwright Testing" in read_res["text"]

        links_res = extract_tool.execute(extract_tool.parse_arguments({"limit": 10}))
        assert links_res.success is True
        assert len(links_res.data["links"]) == 2
        assert any("Documentation Link" in item["text"] for item in links_res.data["links"])
    finally:
        manager.close_browser()


def test_browser_tools_history_and_screenshot(tmp_path: Path, local_html_file: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    try:
        file_url = local_html_file.as_uri()
        manager.open_url(file_url)

        scroll_tool = ScrollPageTool(manager)
        refresh_tool = RefreshPageTool(manager)
        screenshot_tool = TakePageScreenshotTool(manager)

        scroll_res = scroll_tool.execute(scroll_tool.parse_arguments({"direction": "down", "amount": 200}))
        assert scroll_res.success is True

        refresh_res = refresh_tool.execute(refresh_tool.parse_arguments({}))
        assert refresh_res.success is True

        shot_res = screenshot_tool.execute(screenshot_tool.parse_arguments({"filename": "test_shot.png"}))
        assert shot_res.success is True
        saved_path = Path(shot_res.data["path"])
        assert saved_path.is_file()
        assert saved_path.name == "test_shot.png"
    finally:
        manager.close_browser()


def test_browser_tab_management(tmp_path: Path, local_html_file: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    try:
        file_url = local_html_file.as_uri()
        manager.open_url(file_url)

        list_tool = ListTabsTool(manager)
        new_tab_tool = OpenNewTabTool(manager)
        switch_tool = SwitchTabTool(manager)
        close_tab_tool = CloseTabTool(manager)

        tabs_initial = list_tool.execute(list_tool.parse_arguments({}))
        assert len(tabs_initial.data["tabs"]) == 1

        new_tab_res = new_tab_tool.execute(new_tab_tool.parse_arguments({"url": "about:blank"}))
        assert new_tab_res.success is True
        assert new_tab_res.data["tabs_count"] == 2

        switch_res = switch_tool.execute(switch_tool.parse_arguments({"index": 0}))
        assert switch_res.success is True
        assert switch_res.data["current_tab"] == 0

        close_res = close_tab_tool.execute(close_tab_tool.parse_arguments({"index": 1}))
        assert close_res.success is True
        assert close_res.data["remaining_tabs"] == 1
    finally:
        manager.close_browser()


def test_browser_security_permissions(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    manager = BrowserManager(settings)

    click_tool = ClickElementTool(manager)
    type_tool = TypeTextTool(manager)

    assert click_tool.permission_for(click_tool.parse_arguments({"target": "Search Button"})) == PermissionLevel.SAFE
    assert click_tool.permission_for(click_tool.parse_arguments({"target": "Submit Order"})) == PermissionLevel.CONFIRMATION_REQUIRED
    assert click_tool.permission_for(click_tool.parse_arguments({"target": "Confirm Purchase"})) == PermissionLevel.HIGH_RISK

    assert type_tool.permission_for(type_tool.parse_arguments({"target": "username", "text": "john"})) == PermissionLevel.SAFE
    assert type_tool.permission_for(type_tool.parse_arguments({"target": "password", "text": "secret123"})) == PermissionLevel.HIGH_RISK


def test_agent_runtime_browser_commands(tmp_path: Path, local_html_file: Path) -> None:
    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True))
    try:
        file_url = local_html_file.as_uri()

        open_res = runtime.run("Open the browser.")
        assert open_res.task.state == TaskState.COMPLETED

        nav_res = runtime.run(f"Open {file_url}.")
        assert nav_res.task.state == TaskState.COMPLETED
        assert "Jarvis Local Test Page" in nav_res.tool_results[0].content

        title_res = runtime.run("Get page title.")
        assert title_res.task.state == TaskState.COMPLETED
        assert title_res.tool_results[0].content == "Jarvis Local Test Page"

        close_res = runtime.run("Close the browser.")
        assert close_res.task.state == TaskState.COMPLETED
    finally:
        runtime.shutdown()


def test_browser_manager_error_handling(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    try:
        manager.open_browser()
        find_tool = FindElementTool(manager)
        res = find_tool.execute(find_tool.parse_arguments({"target": "#nonexistent-element-xyz", "by": "css"}))
        assert res.success is False
        assert res.error_code == "element_not_found"
        assert res.data["found"] is False
    finally:
        manager.close_browser()


def test_browser_window_visibility_check(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    try:
        manager.open_browser()
        vis_check = manager.verify_visible_window()
        assert "visible" in vis_check
        assert "reason" in vis_check
        state = manager.get_state()
        assert "window_visible" in state
    finally:
        manager.close_browser()


def test_browser_profile_path_resolution(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    assert settings.resolved_browser_profile == (tmp_path / "data" / "browser_profile").resolve()

