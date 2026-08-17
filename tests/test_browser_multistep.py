from unittest.mock import MagicMock, patch

import pytest

from jarvis.application.factory import create_runtime
from jarvis.config import Settings
from jarvis.models.providers import RuleBasedProvider
from jarvis.voice.controller import VoiceController


def test_multistep_browser_plan_generation():
    """TEST 1: Multi-step browser plan is generated with correct dependencies."""
    provider = RuleBasedProvider()
    tools = ["open_application", "open_url", "click_element", "search_website", "read_page"]
    cmd = "Open Chrome and search for YouTube and click on the first result then search for React tutorials."

    plan = provider.create_plan(cmd, tools, [])
    assert len(plan.steps) == 5

    step_names = [s.tool_name for s in plan.steps]
    assert step_names == ["open_application", "open_url", "click_element", "search_website", "read_page"]

    # Verify dependencies
    click_step = next(s for s in plan.steps if s.tool_name == "click_element")
    assert click_step.depends_on == ["step_2"]

    search_site_step = next(s for s in plan.steps if s.tool_name == "search_website")
    assert search_site_step.depends_on == ["step_3"]


def test_browser_session_reused_across_steps(tmp_path):
    """TEST 2: Browser session/context/page is reused across steps without creating new tabs."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    with create_runtime(settings) as runtime:
        mgr = runtime.browser_manager
        mgr.open_url("https://html.duckduckgo.com/html/?q=YouTube")

        res2 = mgr.get_state()
        tabs_count1 = res2["tabs"]

        # Second open_url on existing session should reuse the page
        mgr.open_url("https://www.youtube.com/")
        res4 = mgr.get_state()
        tabs_count2 = res4["tabs"]

        assert tabs_count1 == tabs_count2 == 1


def test_first_result_selection_excludes_nav_links(tmp_path):
    """TEST 3: First result selection excludes header/footer/nav links."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    with create_runtime(settings) as runtime:
        mgr = runtime.browser_manager
        page = mgr.ensure_browser()

        html_content = """
        <html>
            <body>
                <header>
                    <nav>
                        <a href="https://www.google.com/preferences">Settings</a>
                        <a href="https://www.google.com/about">About</a>
                    </nav>
                </header>
                <div class="results">
                    <a href="https://www.youtube.com/" class="result-link">YouTube: Watch and Share Videos</a>
                </div>
            </body>
        </html>
        """
        mgr._run_safely(lambda: page.set_content(html_content))

        cand = mgr._run_safely(lambda: mgr._find_first_valid_search_result(page))
        assert cand is not None
        assert "youtube.com" in cand["href"]
        assert "Preferences" not in cand["text"]


def test_click_result_waits_for_navigation(tmp_path):
    """TEST 4: Click result waits for navigation and updates URL."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    with create_runtime(settings) as runtime:
        mgr = runtime.browser_manager
        page = mgr.ensure_browser()

        html_content = """
        <html>
            <body>
                <a id="target" href="about:blank?target=youtube">YouTube Link</a>
            </body>
        </html>
        """
        mgr._run_safely(lambda: page.set_content(html_content))

        res = mgr.click_element("#target")
        assert res["clicked"] is True
        assert "about:blank?target=youtube" in res["current_url"]


def test_website_search_input_discovery(tmp_path):
    """TEST 5: Website search input is discovered on target site."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    with create_runtime(settings) as runtime:
        mgr = runtime.browser_manager
        page = mgr.ensure_browser()

        html_content = """
        <html>
            <body>
                <form action="/search">
                    <input type="text" name="search_query" placeholder="Search" aria-label="Search">
                    <button type="submit">Search</button>
                </form>
            </body>
        </html>
        """
        mgr._run_safely(lambda: page.set_content(html_content))

        controls = mgr._run_safely(lambda: mgr._find_and_rank_search_controls(page))
        assert len(controls) > 0
        top_control = controls[0]
        assert top_control["score"] > 20
        assert top_control["name"] == "search_query" or top_control["placeholder"] == "search"


def test_target_query_entered_and_submitted(tmp_path):
    """TEST 6: Target query 'React tutorials' is entered and submitted."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    with create_runtime(settings) as runtime:
        mgr = runtime.browser_manager
        page = mgr.ensure_browser()

        html_content = """
        <html>
            <body>
                <form action="/results" method="get">
                    <input type="text" name="q" placeholder="Search">
                    <button type="submit">Go</button>
                </form>
            </body>
        </html>
        """
        mgr._run_safely(lambda: page.set_content(html_content))

        res = mgr.type_text("input[name='q']", "React tutorials", press_enter=True)
        assert res["value"] == "React tutorials"
        assert res["press_enter"] is True


def test_search_results_verified(tmp_path):
    """TEST 7: Search results are verified using site-independent signals."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    with create_runtime(settings) as runtime:
        mgr = runtime.browser_manager
        page = mgr.ensure_browser()

        html_content = """
        <html>
            <head><title>React tutorials - YouTube Search</title></head>
            <body>
                <h1>Results for React tutorials</h1>
                <div class="results">Found 10 videos</div>
            </body>
        </html>
        """
        mgr._run_safely(lambda: page.set_content(html_content))

        verify = mgr._run_safely(lambda: mgr._verify_search_results(page, "React tutorials", "http://initial.com"))
        assert verify["verified"] is True
        assert len(verify["signals"]) >= 2


def test_failure_does_not_falsely_report_success(tmp_path):
    """TEST 8: Failure to find search control or navigate does not falsely report success."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    with create_runtime(settings) as runtime:
        mgr = runtime.browser_manager
        page = mgr.ensure_browser()

        # Page with no interactive elements or inputs
        mgr._run_safely(lambda: page.set_content("<html><body><p>Empty page</p></body></html>"))

        res = mgr.search_website("React tutorials")
        assert res["verified"] is False
        assert res["found"] is False
        assert res["error_type"] == "NO_SEARCH_CONTROL"


def test_click_timeout_url_change_recovery(tmp_path):
    """TEST 9: Click timeout recovers cleanly if URL changed (navigation occurred)."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    with create_runtime(settings) as runtime:
        mgr = runtime.browser_manager
        page = mgr.ensure_browser()

        html_content = """
        <html>
            <body>
                <a id="navlink" href="about:blank?navigated=true">Go Target</a>
            </body>
        </html>
        """
        mgr._run_safely(lambda: page.set_content(html_content))

        mock_loc = MagicMock()
        mock_loc.count.return_value = 1

        def mock_click(*args, **kwargs):
            mgr._run_safely(lambda: page.goto("about:blank?navigated=true"))
            raise TimeoutError("Navigation timeout during click event loop")

        mock_loc.first.click = mock_click

        with patch.object(mgr, "_get_locator", return_value=mock_loc):
            res = mgr.click_element("#navlink")
            assert res["clicked"] is True
            assert res["navigated"] is True
            assert "navigated=true" in res["current_url"]


def test_voice_and_typed_use_same_browser_workflow(tmp_path):
    """TEST 10: Voice and typed requests produce identical multi-step browser plan."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", model_provider="rule_based")
    with create_runtime(settings) as runtime:
        controller = VoiceController(runtime, settings)
        cmd = "Open Chrome and search for YouTube and click on the first result then search for React tutorials."

        typed_plan = runtime.planner.provider.create_plan(cmd, [t for t in runtime.tools.names()], [])
        voice_plan = controller.runtime.planner.provider.create_plan(cmd, [t for t in runtime.tools.names()], [])

        assert [s.tool_name for s in typed_plan.steps] == [s.tool_name for s in voice_plan.steps]
        assert len(typed_plan.steps) == len(voice_plan.steps)


def test_regression_multi_action_browser_parsing():
    """REGRESSION TEST 1: 'open chrome click google.com click on second result then search f2broomskvl click on second result'."""
    provider = RuleBasedProvider()
    tools = ["open_application", "open_url", "click_element", "search_website", "read_page"]
    cmd = "open chrome click google.com click on second result then search f2broomskvl click on second result"

    plan = provider.create_plan(cmd, tools, [])
    assert len(plan.steps) >= 5

    # Check open_url receives valid URL only and no natural language
    open_url_step = next(s for s in plan.steps if s.tool_name == "open_url")
    url_arg = open_url_step.arguments.get("url", "")
    assert url_arg == "https://www.google.com"
    assert "open chrome" not in url_arg
    assert "click" not in url_arg

    # Check click element steps map to second result
    click_steps = [s for s in plan.steps if s.tool_name == "click_element"]
    assert len(click_steps) >= 2
    assert "second result" in click_steps[0].arguments.get("target", "").lower()

    # Check dependencies
    assert open_url_step.depends_on == ["step_1"]
    assert click_steps[0].depends_on == ["step_2"]


def test_regression_open_chrome_and_search_youtube():
    """REGRESSION TEST 2: 'open chrome and search youtube'."""
    provider = RuleBasedProvider()
    tools = ["open_application", "open_url", "search_website", "read_page"]
    cmd = "open chrome and search youtube"

    plan = provider.create_plan(cmd, tools, [])
    assert len(plan.steps) >= 2
    assert plan.steps[0].tool_name in ("open_application", "open_browser")


def test_regression_open_google_com():
    """REGRESSION TEST 3: 'open google.com'."""
    provider = RuleBasedProvider()
    tools = ["open_url", "open_application"]
    cmd = "open google.com"

    plan = provider.create_plan(cmd, tools, [])
    assert plan.steps[0].tool_name == "open_url"
    assert plan.steps[0].arguments.get("url") == "https://www.google.com"


def test_regression_search_f2broomskvl():
    """REGRESSION TEST 4: 'search f2broomskvl'."""
    provider = RuleBasedProvider()
    tools = ["search_website", "web_search", "open_url"]
    cmd = "search f2broomskvl"

    plan = provider.create_plan(cmd, tools, [])
    assert plan.steps[0].tool_name in ("search_website", "web_search", "open_url")


def test_regression_click_second_result():
    """REGRESSION TEST 5: 'click second result'."""
    provider = RuleBasedProvider()
    tools = ["click_element", "read_page"]
    cmd = "click second result"

    plan = provider.create_plan(cmd, tools, [])
    assert plan.steps[0].tool_name == "click_element"
    assert "second result" in plan.steps[0].arguments.get("target", "").lower()


def test_regression_multi_step_youtube_react():
    """REGRESSION TEST 6: 'open chrome and search for youtube and click the first result then search for react tutorials'."""
    provider = RuleBasedProvider()
    tools = ["open_application", "open_url", "click_element", "search_website", "read_page"]
    cmd = "open chrome and search for youtube and click the first result then search for react tutorials"

    plan = provider.create_plan(cmd, tools, [])
    tool_sequence = [s.tool_name for s in plan.steps]
    assert tool_sequence[:4] == ["open_application", "open_url", "click_element", "search_website"]


def test_regression_llm_question_routing():
    """REGRESSION TEST 7: 'What is an LLM?' is classified as NORMAL_LLM."""
    from jarvis.agents.specialists import AgentRouter, RequestIntent
    router = AgentRouter()
    intent = router.classify_intent("What is an LLM?")
    assert intent == RequestIntent.NORMAL_LLM


def test_regression_web_search_routing():
    """REGRESSION TEST 8: 'What is the latest React version?' is classified as WEB_SEARCH."""
    from jarvis.agents.specialists import AgentRouter, RequestIntent
    router = AgentRouter()
    intent = router.classify_intent("What is the latest React version?")
    assert intent == RequestIntent.WEB_SEARCH


def test_regression_open_url_tool_validation(tmp_path):
    """REGRESSION TEST 9: Direct open_url tool execution validation."""
    from jarvis.tools.browser import OpenUrlInput, OpenUrlTool
    mock_mgr = MagicMock()
    mock_mgr.open_url.return_value = {"verified": True, "url": "https://google.com", "title": "Google", "status_code": 200}
    tool = OpenUrlTool(mock_mgr)

    # Valid URL succeeds
    valid_res = tool.execute(OpenUrlInput(url="https://google.com"))
    assert valid_res.success is True

    # Natural language command text is rejected as INVALID_URL_ARGUMENT
    invalid_res = tool.execute(OpenUrlInput(url="open chrome click google.com click on second result"))
    assert invalid_res.success is False
    assert invalid_res.error_code == "INVALID_URL_ARGUMENT"
    assert "INVALID_URL_ARGUMENT" in invalid_res.content
    assert mock_mgr.open_url.call_count == 1


def test_youtube_search_uses_youtube_search_ui():
    """Verify 'Open YouTube and search React tutorials' navigates to youtube.com and uses search_website."""
    provider = RuleBasedProvider()
    tools = ["open_url", "search_website", "read_page"]
    plan = provider.create_plan("Open YouTube and search React tutorials", tools, [])
    assert len(plan.steps) >= 2
    assert plan.steps[0].tool_name == "open_url"
    assert plan.steps[0].arguments.get("url") == "https://www.youtube.com"
    assert plan.steps[1].tool_name == "search_website"
    assert plan.steps[1].arguments.get("query") == "React tutorials"
    assert "duckduckgo" not in plan.steps[0].arguments.get("url", "").lower()


def test_github_search_uses_github_search_ui():
    """Verify 'Open GitHub and search React' navigates to github.com and uses search_website."""
    provider = RuleBasedProvider()
    tools = ["open_url", "search_website", "read_page"]
    plan = provider.create_plan("Open GitHub and search React", tools, [])
    assert len(plan.steps) >= 2
    assert plan.steps[0].tool_name == "open_url"
    assert plan.steps[0].arguments.get("url") == "https://github.com"
    assert plan.steps[1].tool_name == "search_website"
    assert plan.steps[1].arguments.get("query") == "React"


def test_google_search_uses_google_search_ui():
    """Verify 'Open Google and search Python tutorials' navigates to google.com and uses search_website."""
    provider = RuleBasedProvider()
    tools = ["open_url", "search_website", "read_page"]
    plan = provider.create_plan("Open Google and search Python tutorials", tools, [])
    assert len(plan.steps) >= 2
    assert plan.steps[0].tool_name == "open_url"
    assert plan.steps[0].arguments.get("url") == "https://www.google.com"
    assert plan.steps[1].tool_name == "search_website"
    assert plan.steps[1].arguments.get("query") == "Python tutorials"


def test_reddit_search_uses_reddit_search_ui():
    """Verify 'Open Reddit and search Python' navigates to reddit.com and uses search_website."""
    provider = RuleBasedProvider()
    tools = ["open_url", "search_website", "read_page"]
    plan = provider.create_plan("Open Reddit and search Python", tools, [])
    assert len(plan.steps) >= 2
    assert plan.steps[0].tool_name == "open_url"
    assert plan.steps[0].arguments.get("url") == "https://www.reddit.com"
    assert plan.steps[1].tool_name == "search_website"
    assert plan.steps[1].arguments.get("query") == "Python"


def test_generic_web_search_uses_duckduckgo():
    """Verify 'Search the web for React tutorials' routes to WEB_SEARCH using web_search tool."""
    from jarvis.agents.specialists import AgentRouter, RequestIntent
    router = AgentRouter()
    intent = router.classify_intent("Search the web for React tutorials")
    assert intent == RequestIntent.WEB_SEARCH

    provider = RuleBasedProvider()
    tools = ["web_search", "open_url", "search_website"]
    plan = provider.create_plan("Search the web for React tutorials", tools, [])
    assert plan.steps[0].tool_name == "web_search"


def test_target_site_search_is_not_web_search():
    """Verify target-site search queries are classified as BROWSER_SITE_SEARCH, not WEB_SEARCH."""
    from jarvis.agents.specialists import AgentRouter, RequestIntent
    router = AgentRouter()
    assert router.classify_intent("Open YouTube and search React tutorials") == RequestIntent.BROWSER_SITE_SEARCH
    assert router.classify_intent("Open GitHub and search React") == RequestIntent.BROWSER_SITE_SEARCH
    assert router.classify_intent("Open Reddit and search Python") == RequestIntent.BROWSER_SITE_SEARCH


def test_open_youtube_then_search_reuses_browser_session():
    """Verify YouTube open and search actions execute within the same browser session manager instance."""
    from jarvis.browser.manager import BrowserManager
    mock_page = MagicMock()
    mock_page.url = "https://www.youtube.com"
    mock_page.title.return_value = "YouTube"
    mock_resp = MagicMock()
    mock_resp.status = 200
    mock_page.goto.return_value = mock_resp

    mock_settings = MagicMock()
    mock_settings.browser_headless = True
    bm = BrowserManager(mock_settings)
    with patch.object(bm, "ensure_browser", return_value=mock_page):
        with patch.object(bm, "_find_and_rank_search_controls", return_value=[{"selector": "input[name='search_query']", "score": 100}]):
            res1 = bm.open_url("https://www.youtube.com")
            bm.search_website("React tutorials")
            assert res1["verified"] is True
            assert bm.ensure_browser.call_count >= 1


def test_open_github_then_search_reuses_browser_session():
    """Verify GitHub open and search actions execute within the same browser session manager instance."""
    from jarvis.browser.manager import BrowserManager
    mock_page = MagicMock()
    mock_page.url = "https://github.com"
    mock_page.title.return_value = "GitHub"
    mock_resp = MagicMock()
    mock_resp.status = 200
    mock_page.goto.return_value = mock_resp

    mock_settings = MagicMock()
    mock_settings.browser_headless = True
    bm = BrowserManager(mock_settings)
    with patch.object(bm, "ensure_browser", return_value=mock_page):
        with patch.object(bm, "_find_and_rank_search_controls", return_value=[{"selector": "input[name='q']", "score": 100}]):
            res1 = bm.open_url("https://github.com")
            bm.search_website("React")
            assert res1["verified"] is True
            assert bm.ensure_browser.call_count >= 1


def test_youtube_search_then_click_first_result():
    """Verify 'Open YouTube and search React tutorials and click the first result' builds sequence."""
    provider = RuleBasedProvider()
    tools = ["open_url", "search_website", "click_element", "read_page"]
    plan = provider.create_plan("Open YouTube and search React tutorials and click the first result", tools, [])
    assert len(plan.steps) == 4
    assert plan.steps[0].tool_name == "open_url"
    assert plan.steps[1].tool_name == "search_website"
    assert plan.steps[2].tool_name == "click_element"
    assert plan.steps[2].arguments.get("target") == "first result"
    assert plan.steps[3].tool_name == "read_page"


def test_github_search_then_click_second_result():
    """Verify 'Open GitHub and search React repositories then click the second result' builds sequence."""
    provider = RuleBasedProvider()
    tools = ["open_url", "search_website", "click_element", "read_page"]
    plan = provider.create_plan("Open GitHub and search React repositories then click the second result", tools, [])
    assert len(plan.steps) == 4
    assert plan.steps[0].tool_name == "open_url"
    assert plan.steps[1].tool_name == "search_website"
    assert plan.steps[2].tool_name == "click_element"
    assert plan.steps[2].arguments.get("target") == "second result"
    assert plan.steps[3].tool_name == "read_page"


def test_compound_site_search_execution():
    """Verify compound site search produces sequential dependency chain across steps."""
    provider = RuleBasedProvider()
    tools = ["open_url", "search_website", "click_element", "read_page"]
    plan = provider.create_plan("Open Reddit and search Python and click the first result", tools, [])
    assert plan.steps[1].depends_on == ["step_1"]
    assert plan.steps[2].depends_on == ["step_2"]
    assert plan.steps[3].depends_on == ["step_3"]


def test_voice_site_search_uses_same_runtime(tmp_path):
    """Verify typed and voice site-search queries produce identical intent classification and execution runtime."""
    from jarvis.agents.specialists import AgentRouter, RequestIntent
    router = AgentRouter()
    typed_intent = router.classify_intent("Open YouTube and search React tutorials")
    voice_intent = router.classify_intent("open youtube and search react tutorials")
    assert typed_intent == voice_intent == RequestIntent.BROWSER_SITE_SEARCH


def test_site_search_does_not_construct_duckduckgo_site_query():
    """Verify site search plan uses direct target site homepage and search_website, not site:duckduckgo."""
    provider = RuleBasedProvider()
    tools = ["open_url", "search_website", "read_page"]
    plan = provider.create_plan("Open YouTube and search React tutorials", tools, [])
    for step in plan.steps:
        url_arg = step.arguments.get("url", "")
        assert "duckduckgo" not in url_arg.lower()
        assert "site:youtube" not in url_arg.lower()


def test_user_required_case_a_open_youtube_and_search_react_tutorials_then_click_first_result():
    """Test A: 'Open YouTube and search React tutorials then click the first result'."""
    provider = RuleBasedProvider()
    tools = ["open_url", "search_website", "click_element", "read_page"]
    plan = provider.create_plan("Open YouTube and search React tutorials then click the first result", tools, [])
    assert len(plan.steps) == 4
    assert plan.steps[0].tool_name == "open_url"
    assert "youtube.com" in plan.steps[0].arguments["url"]
    assert plan.steps[1].tool_name == "search_website"
    assert plan.steps[1].arguments["query"] == "React tutorials"
    assert plan.steps[1].depends_on == ["step_1"]
    assert plan.steps[2].tool_name == "click_element"
    assert plan.steps[2].arguments["target"] == "first result"
    assert plan.steps[2].depends_on == ["step_2"]


def test_user_required_case_b_open_youtube_and_search_python_tutorial_then_click_second_result():
    """Test B: 'Open YouTube and search Python tutorial then click the second result'."""
    provider = RuleBasedProvider()
    tools = ["open_url", "search_website", "click_element", "read_page"]
    plan = provider.create_plan("Open YouTube and search Python tutorial then click the second result", tools, [])
    assert len(plan.steps) == 4
    assert plan.steps[0].tool_name == "open_url"
    assert "youtube.com" in plan.steps[0].arguments["url"]
    assert plan.steps[1].tool_name == "search_website"
    assert plan.steps[1].arguments["query"] == "Python tutorial"
    assert plan.steps[2].tool_name == "click_element"
    assert plan.steps[2].arguments["target"] == "second result"


def test_user_required_case_c_open_github_and_search_react_then_click_first_result():
    """Test C: 'Open GitHub and search React then click the first result'."""
    provider = RuleBasedProvider()
    tools = ["open_url", "search_website", "click_element", "read_page"]
    plan = provider.create_plan("Open GitHub and search React then click the first result", tools, [])
    assert len(plan.steps) == 4
    assert plan.steps[0].tool_name == "open_url"
    assert "github.com" in plan.steps[0].arguments["url"]
    assert plan.steps[1].tool_name == "search_website"
    assert plan.steps[1].arguments["query"] == "React"
    assert plan.steps[2].tool_name == "click_element"
    assert plan.steps[2].arguments["target"] == "first result"


def test_user_required_case_d_search_the_web_for_react_tutorials():
    """Test D: 'Search the web for React tutorials'."""
    provider = RuleBasedProvider()
    tools = ["open_url", "web_search", "search_website", "read_page"]
    plan = provider.create_plan("Search the web for React tutorials", tools, [])
    assert any(s.tool_name in ("web_search", "open_url") for s in plan.steps)
    assert not any(s.tool_name == "search_website" for s in plan.steps)


def test_user_required_case_e_open_youtube_and_search_react_tutorials_no_click():
    """Test E: 'Open YouTube and search React tutorials'."""
    provider = RuleBasedProvider()
    tools = ["open_url", "search_website", "click_element", "read_page"]
    plan = provider.create_plan("Open YouTube and search React tutorials", tools, [])
    assert len(plan.steps) == 3
    assert plan.steps[0].tool_name == "open_url"
    assert plan.steps[1].tool_name == "search_website"
    assert not any(s.tool_name == "click_element" for s in plan.steps)


def test_extract_result_index_mapping():
    """Verify natural language digits and ordinal words map correctly to 1-based indices."""
    from jarvis.browser.manager import extract_result_index

    assert extract_result_index("click 1") == 1
    assert extract_result_index("click 2") == 2
    assert extract_result_index("click 3") == 3
    assert extract_result_index("click 5") == 5

    assert extract_result_index("click first result") == 1
    assert extract_result_index("click second result") == 2
    assert extract_result_index("click third result") == 3
    assert extract_result_index("click fourth result") == 4
    assert extract_result_index("click fifth result") == 5

    assert extract_result_index("click 1st result") == 1
    assert extract_result_index("click 2nd result") == 2
    assert extract_result_index("click 3rd result") == 3
    assert extract_result_index("click 4th result") == 4

    assert extract_result_index("click 0") == 0
    assert extract_result_index("click 999") == 999


def test_mock_browser_result_indexing_selection(tmp_path):
    """Verify click_element clicks exact N-th result and rejects out-of-bounds indices."""
    from jarvis.application.factory import create_runtime
    from jarvis.config import Settings

    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    with create_runtime(settings) as runtime:
        mgr = runtime.browser_manager
        page = mgr.ensure_browser()

        html_content = """
        <html>
            <body>
                <div id="results">
                    <a id="res1" href="https://example.com/result1">Result 1 Title</a>
                    <a id="res2" href="https://example.com/result2">Result 2 Title</a>
                    <a id="res3" href="https://example.com/result3">Result 3 Title</a>
                    <a id="res4" href="https://example.com/result4">Result 4 Title</a>
                </div>
            </body>
        </html>
        """

        # Test click 1
        mgr._run_safely(lambda: page.set_content(html_content))
        res1 = mgr.click_element("click 1")
        assert res1["clicked"] is True
        assert "result1" in res1["current_url"]

        # Test click 2
        mgr._run_safely(lambda: page.set_content(html_content))
        res2 = mgr.click_element("click 2")
        assert res2["clicked"] is True
        assert "result2" in res2["current_url"]

        # Test click 3
        mgr._run_safely(lambda: page.set_content(html_content))
        res3 = mgr.click_element("click 3")
        assert res3["clicked"] is True
        assert "result3" in res3["current_url"]

        # Test click fourth result
        mgr._run_safely(lambda: page.set_content(html_content))
        res4 = mgr.click_element("click the fourth result")
        assert res4["clicked"] is True
        assert "result4" in res4["current_url"]

        # Test out-of-range click 999
        mgr._run_safely(lambda: page.set_content(html_content))
        with pytest.raises(ValueError, match=r"\[failed\] Search result 999 is not available\. Found 4 results"):
            mgr.click_element("click 999")

        # Test invalid click 0
        mgr._run_safely(lambda: page.set_content(html_content))
        with pytest.raises(ValueError, match=r"\[failed\] Result index must be 1 or greater"):
            mgr.click_element("click 0")


def test_open_youtube_and_search_songs_search_only():
    """TEST 1: 'Open YouTube and search songs' produces a search-only plan with NO click step."""
    provider = RuleBasedProvider()
    tools = ["open_url", "search_website", "click_element", "read_page"]
    plan = provider.create_plan("Open YouTube and search songs", tools, [])
    tool_names = [s.tool_name for s in plan.steps]
    assert "click_element" not in tool_names
    assert "open_url" in tool_names
    assert "search_website" in tool_names


def test_open_youtube_and_search_songs_and_click():
    """TEST 2: 'Open YouTube and search songs and click' generates plan clicking the first relevant search result."""
    provider = RuleBasedProvider()
    tools = ["open_url", "search_website", "click_element", "read_page"]
    plan = provider.create_plan("Open YouTube and search songs and click", tools, [])
    tool_names = [s.tool_name for s in plan.steps]
    assert "click_element" in tool_names
    click_step = next(s for s in plan.steps if s.tool_name == "click_element")
    assert click_step.arguments.get("target") == "first result"


def test_open_youtube_and_search_songs_and_click_the_result():
    """TEST 3: 'Open YouTube and search songs and click the result' clicks the first relevant search result."""
    provider = RuleBasedProvider()
    tools = ["open_url", "search_website", "click_element", "read_page"]
    plan = provider.create_plan("Open YouTube and search songs and click the result", tools, [])
    tool_names = [s.tool_name for s in plan.steps]
    assert "click_element" in tool_names
    click_step = next(s for s in plan.steps if s.tool_name == "click_element")
    assert click_step.arguments.get("target") == "first result"


def test_no_youtube_search_results_clean_failure(tmp_path):
    """TEST 4: When no YouTube search results exist, click_element returns a clean failure without clicking unrelated elements."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    with create_runtime(settings) as runtime:
        mgr = runtime.browser_manager
        page = mgr.ensure_browser()

        html_content = "<html><body><header><nav><a href='/about'>About</a></nav></header><div>No results</div></body></html>"
        def handle_route(route):
            route.fulfill(status=200, content_type="text/html", body=html_content)

        mgr._run_safely(lambda: page.route("https://www.youtube.com/results*", handle_route))
        mgr._run_safely(lambda: page.goto("https://www.youtube.com/results?search_query=songs"))

        with pytest.raises(ValueError, match=r"\[failed\] No YouTube search results were found"):
            mgr.click_element("first result")


def test_youtube_search_clicks_first_relevant_video_result(tmp_path):
    """TEST 5: Verify click_element selects the first actual video result on YouTube, ignoring nav/ad links."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    with create_runtime(settings) as runtime:
        mgr = runtime.browser_manager
        page = mgr.ensure_browser()

        html_content = """
        <html>
            <head><title>YouTube Search Results</title></head>
            <body>
                <header>
                    <nav><a href="/feed/subscriptions">Subscriptions</a></nav>
                </header>
                <div id="contents">
                    <ytd-promoted-video-renderer>
                        <a href="/watch?v=ad_video">Ad Video</a>
                    </ytd-promoted-video-renderer>
                    <ytd-video-renderer>
                        <a id="video-title-1" href="/watch?v=first_real_video">First Real Video</a>
                    </ytd-video-renderer>
                    <ytd-video-renderer>
                        <a id="video-title-2" href="/watch?v=second_real_video">Second Real Video</a>
                    </ytd-video-renderer>
                </div>
            </body>
        </html>
        """
        def handle_route(route):
            route.fulfill(status=200, content_type="text/html", body=html_content)

        mgr._run_safely(lambda: page.route("https://www.youtube.com/results*", handle_route))
        mgr._run_safely(lambda: page.goto("https://www.youtube.com/results?search_query=songs"))

        res = mgr.click_element("first result")
        assert res["clicked"] is True
        assert "watch?v=first_real_video" in res["current_url"]
        assert "ad_video" not in res["current_url"]
        assert "subscriptions" not in res["current_url"]




