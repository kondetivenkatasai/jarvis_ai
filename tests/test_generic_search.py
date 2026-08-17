from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from jarvis.browser.manager import BrowserManager
from jarvis.config import Settings
from jarvis.tools.browser import SearchWebsiteInput, SearchWebsiteTool


def test_search_element_ranker_type_search(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    mock_page = MagicMock()
    mock_page.url = "https://example.com"
    mock_page.title.return_value = "Example Page"

    # Mock candidate search controls returned by evaluate JS
    candidates = [
        {"selector": "input[type='search']", "score": 90, "type": "search", "name": "q"},
        {"selector": "input[name='other']", "score": 10, "type": "text", "name": "other"},
    ]

    with patch.object(manager, "ensure_browser", return_value=mock_page):
        with patch.object(manager, "_find_and_rank_search_controls", return_value=candidates):
            with patch.object(manager, "_verify_search_results", return_value={"verified": True}):
                res = manager.search_website("Python")
                assert res["verified"] is True
                assert res["query"] == "Python"
    manager.shutdown()


def test_search_element_ranker_role_searchbox(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    mock_page = MagicMock()
    mock_page.url = "https://example.com"
    mock_page.title.return_value = "Example Page"

    candidates = [
        {"selector": "div[role='searchbox']", "score": 85, "role": "searchbox"},
    ]

    with patch.object(manager, "ensure_browser", return_value=mock_page):
        with patch.object(manager, "_find_and_rank_search_controls", return_value=candidates):
            with patch.object(manager, "_verify_search_results", return_value={"verified": True}):
                res = manager.search_website("FastAPI")
                assert res["verified"] is True
    manager.shutdown()


def test_search_element_ranker_aria_label(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    mock_page = MagicMock()
    mock_page.url = "https://example.com"
    mock_page.title.return_value = "Example Page"

    candidates = [
        {"selector": "input[aria-label='Search site']", "score": 75, "ariaLabel": "Search site"},
    ]

    with patch.object(manager, "ensure_browser", return_value=mock_page):
        with patch.object(manager, "_find_and_rank_search_controls", return_value=candidates):
            with patch.object(manager, "_verify_search_results", return_value={"verified": True}):
                res = manager.search_website("React")
                assert res["verified"] is True
    manager.shutdown()


def test_search_element_ranker_placeholder(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    mock_page = MagicMock()
    mock_page.url = "https://example.com"
    mock_page.title.return_value = "Example Page"

    candidates = [
        {"selector": "input[placeholder='Search items...']", "score": 65, "placeholder": "Search items..."},
    ]

    with patch.object(manager, "ensure_browser", return_value=mock_page):
        with patch.object(manager, "_find_and_rank_search_controls", return_value=candidates):
            with patch.object(manager, "_verify_search_results", return_value={"verified": True}):
                res = manager.search_website("Laptops")
                assert res["verified"] is True
    manager.shutdown()


def test_search_element_ranker_name_search(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    mock_page = MagicMock()
    mock_page.url = "https://example.com"
    mock_page.title.return_value = "Example Page"

    candidates = [
        {"selector": "input[name='search_query']", "score": 60, "name": "search_query"},
    ]

    with patch.object(manager, "ensure_browser", return_value=mock_page):
        with patch.object(manager, "_find_and_rank_search_controls", return_value=candidates):
            with patch.object(manager, "_verify_search_results", return_value={"verified": True}):
                res = manager.search_website("C++")
                assert res["verified"] is True
    manager.shutdown()


def test_search_element_form_context(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    mock_page = MagicMock()
    mock_page.url = "https://example.com"
    mock_page.title.return_value = "Example Page"

    candidates = [
        {"selector": "form[role='search'] input", "score": 80, "in_search_form": True},
    ]

    with patch.object(manager, "ensure_browser", return_value=mock_page):
        with patch.object(manager, "_find_and_rank_search_controls", return_value=candidates):
            with patch.object(manager, "_verify_search_results", return_value={"verified": True}):
                res = manager.search_website("Artificial Intelligence")
                assert res["verified"] is True
    manager.shutdown()


def test_two_stage_submission_enter_key(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    mock_page = MagicMock()
    mock_page.url = "https://example.com"
    mock_page.title.return_value = "Example Page"

    candidates = [{"selector": "input#search", "score": 90}]

    with patch.object(manager, "ensure_browser", return_value=mock_page):
        with patch.object(manager, "_find_and_rank_search_controls", return_value=candidates):
            with patch.object(manager, "_verify_search_results", return_value={"verified": True}):
                res = manager.search_website("Pytest")
                assert res["verified"] is True
                assert res["submission_stage"] == 1
    manager.shutdown()


def test_two_stage_submission_submit_button_fallback(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    mock_page = MagicMock()
    mock_page.url = "https://example.com"
    mock_page.title.return_value = "Example Page"

    candidates = [{"selector": "input#search", "score": 90}]

    # Return verified=False on stage 1 (Enter), then verified=True on stage 2 (Submit Button)
    verify_responses = [{"verified": False}, {"verified": True}]

    with patch.object(manager, "ensure_browser", return_value=mock_page):
        with patch.object(manager, "_find_and_rank_search_controls", return_value=candidates):
            with patch.object(manager, "_find_associated_submit_button", return_value="button[type='submit']"):
                with patch.object(manager, "_verify_search_results", side_effect=verify_responses):
                    res = manager.search_website("Playwright")
                    assert res["verified"] is True
                    assert res["submission_stage"] == 2
    manager.shutdown()


def test_overlay_search_toggle_discovery(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    mock_page = MagicMock()
    mock_page.url = "https://example.com"
    mock_page.title.return_value = "Example Page"

    mock_loc = MagicMock()
    mock_loc.count.return_value = 1
    mock_loc.first.is_visible.return_value = True
    mock_page.locator.return_value = mock_loc

    # First call returns no candidates, second call after overlay click returns candidate
    controls_responses = [[], [{"selector": "input#search", "score": 90}]]

    with patch.object(manager, "ensure_browser", return_value=mock_page):
        with patch.object(manager, "_find_and_rank_search_controls", side_effect=controls_responses):
            with patch.object(manager, "_verify_search_results", return_value={"verified": True}):
                res = manager.search_website("Python")
                assert res["verified"] is True
    manager.shutdown()


def test_search_verification_signals(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    mock_page = MagicMock()
    mock_page.url = "https://example.com/search?q=Python"
    mock_page.title.return_value = "Python Search Results"
    mock_page.inner_text.return_value = "Showing search results for Python"
    mock_page.locator.return_value.count.return_value = 5

    res = manager._verify_search_results(mock_page, "Python", "https://example.com")
    assert res["verified"] is True
    assert len(res["signals"]) >= 3
    manager.shutdown()


def test_no_search_control_failure(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    mock_page = MagicMock()
    mock_page.url = "https://example.com"
    mock_page.title.return_value = "No Search Page"

    with patch.object(manager, "ensure_browser", return_value=mock_page):
        with patch.object(manager, "_find_and_rank_search_controls", return_value=[]):
            res = manager.search_website("Python")
            assert res["verified"] is False
            assert res["found"] is False
            assert res["error_type"] == "NO_SEARCH_CONTROL"
            assert "couldn't find a usable search control" in res["message"]
    manager.shutdown()


def test_captcha_anti_bot_detection(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    mock_page = MagicMock()
    mock_page.url = "https://example.com/sorry/index"
    mock_page.title.return_value = "Attention Required! | Cloudflare"

    with patch.object(manager, "ensure_browser", return_value=mock_page):
        res = manager.search_website("Python")
        assert res["verified"] is False
        assert res["blocked"] is True
        assert res["error_type"] == "SEARCH_BLOCKED"
    manager.shutdown()


def test_login_required_detection(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)

    mock_page = MagicMock()
    mock_page.url = "https://example.com/login"
    mock_page.title.return_value = "Log In to Continue"

    with patch.object(manager, "ensure_browser", return_value=mock_page):
        res = manager.search_website("Python")
        assert res["verified"] is False
        assert res["login_required"] is True
        assert res["error_type"] == "LOGIN_REQUIRED"
        assert "Login is required" in res["message"]
    manager.shutdown()


def test_search_website_tool_execution(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    manager = BrowserManager(settings)
    tool = SearchWebsiteTool(manager)

    with patch.object(manager, "search_website", return_value={"verified": True, "url": "https://example.com/results", "message": "Successfully searched for 'Python'"}):
        result = tool.execute(SearchWebsiteInput(query="Python"))
        assert result.success is True
        assert "Successfully searched" in result.content

    with patch.object(manager, "search_website", return_value={"verified": False, "found": False, "message": "I couldn't find a usable search control on this website."}):
        result = tool.execute(SearchWebsiteInput(query="Python"))
        assert result.success is False
        assert result.error_code == "NO_SEARCH_CONTROL"
    manager.shutdown()
