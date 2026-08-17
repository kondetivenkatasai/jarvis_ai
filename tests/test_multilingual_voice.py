from unittest.mock import MagicMock, patch

from jarvis.application.factory import create_runtime
from jarvis.config import Settings
from jarvis.language.multilingual import LanguageType, MultilingualProcessor
from jarvis.models.providers import RuleBasedProvider


def test_multilingual_language_detection():
    """Verify automatic language detection across English, Telugu script, Tenglish, and Mixed speech."""
    p = MultilingualProcessor()

    assert p.detect_language("Open calculator.") == LanguageType.ENGLISH
    assert p.detect_language("calculator open cheyyi") in (LanguageType.TENGLISH, LanguageType.MIXED)
    assert p.detect_language("క్యాలిక్యులేటర్ ఓపెన్ చెయ్యి") == LanguageType.TELUGU_SCRIPT
    assert p.detect_language("GitHub open chesi naa repo find cheyyi") == LanguageType.MIXED


def test_multilingual_desktop_calculator_equivalence():
    """Verify Desktop 'open calculator' yields equivalent canonical command across English, Tenglish, and Telugu."""
    p = MultilingualProcessor()

    c1 = p.normalize("Open calculator.")
    c2 = p.normalize("calculator open cheyyi")
    c3 = p.normalize("క్యాలిక్యులేటర్ ఓపెన్ చెయ్యి")

    assert c1.canonical_command.lower() in ("open calculator.", "open calculator")
    assert c2.canonical_command.lower() == "open calculator"
    assert c3.canonical_command.lower() == "open calculator"
    assert c2.primary_intent == "OPEN"
    assert c3.primary_intent == "OPEN"


def test_multilingual_browser_github_equivalence():
    """Verify Browser 'open github' yields equivalent canonical command across English, Tenglish, and Telugu."""
    p = MultilingualProcessor()

    c1 = p.normalize("Open GitHub.")
    c2 = p.normalize("GitHub open cheyyi")
    c3 = p.normalize("GitHub ఓపెన్ చెయ్యి")

    assert "github" in c1.canonical_command.lower()
    assert c2.canonical_command.lower() == "open github"
    assert c3.canonical_command.lower() == "open github"


def test_multilingual_filesystem_create_folder_equivalence():
    """Verify Filesystem 'create folder' yields equivalent canonical command across English, Tenglish, and Telugu."""
    p = MultilingualProcessor()

    c1 = p.normalize("Create a folder called Projects.")
    c2 = p.normalize("Projects ane folder create cheyyi")
    c3 = p.normalize("Projects అనే folder create చెయ్యి")

    assert "projects" in c1.canonical_command.lower()
    assert c2.canonical_command.lower() == "create a folder called projects"
    assert c3.canonical_command.lower() == "create a folder called projects"


def test_multilingual_system_python_version_equivalence():
    """Verify System 'check python version' yields equivalent canonical command across English, Tenglish, and Telugu."""
    p = MultilingualProcessor()

    c1 = p.normalize("Check my Python version.")
    c2 = p.normalize("naa Python version check cheyyi")
    c3 = p.normalize("నా Python version check చెయ్యి")

    assert "python" in c1.canonical_command.lower()
    assert c2.canonical_command.lower() == "check my python version"
    assert c3.canonical_command.lower() == "check my python version"


def test_multilingual_developer_run_tests_equivalence():
    """Verify Developer 'run tests' yields equivalent canonical command across English, Tenglish, and Telugu."""
    p = MultilingualProcessor()

    c1 = p.normalize("Run my tests.")
    c2 = p.normalize("naa tests run cheyyi")
    c3 = p.normalize("నా tests run చెయ్యి")

    assert "tests" in c1.canonical_command.lower()
    assert c2.canonical_command.lower() == "run my tests"
    assert c3.canonical_command.lower() == "run my tests"


def test_multilingual_memory_remember_equivalence():
    """Verify Memory 'remember preference' yields equivalent canonical command across English, Tenglish, and Telugu."""
    p = MultilingualProcessor()

    c1 = p.normalize("Remember that I prefer concise answers.")
    c2 = p.normalize("nenu concise answers prefer chestanu ani gurthupettuko")
    c3 = p.normalize("నేను concise answers ఇష్టపడతాను అని గుర్తుపెట్టుకో")

    assert "concise answers" in c1.canonical_command.lower()
    assert c2.canonical_command.lower() == "remember that i prefer concise answers"
    assert c3.canonical_command.lower() == "remember that i prefer concise answers"


def test_multilingual_youtube_search_and_click_result_4():
    """Test 1: youtube open chesi venky ani search chey 4 result ni click chey."""
    p = MultilingualProcessor()
    res = p.normalize("youtube open chesi venky ani search chey 4 result ni click chey")
    assert res.canonical_command.lower() == "open youtube and search venky and click result 4"


def test_multilingual_youtube_search_and_click_result_2():
    """Test 2: youtube open chesi python videos search chey 2 result ni click chey."""
    p = MultilingualProcessor()
    res = p.normalize("youtube open chesi python videos search chey 2 result ni click chey")
    assert res.canonical_command.lower() == "open youtube and search python videos and click result 2"


def test_multilingual_youtube_search_and_click_result_3():
    """Test 3: youtube open chesi songs search chesi 3rd result click chey."""
    p = MultilingualProcessor()
    res = p.normalize("youtube open chesi songs search chesi 3rd result click chey")
    assert res.canonical_command.lower() == "open youtube and search songs and click result 3"


def test_multilingual_youtube_open_only():
    """Test 4: youtube open chey -> open youtube only."""
    p = MultilingualProcessor()
    res = p.normalize("youtube open chey")
    assert res.canonical_command.lower() == "open youtube"


def test_multilingual_youtube_open_and_search_no_click():
    """Test 5: youtube open chesi songs search chey -> open youtube and search songs (No click)."""
    p = MultilingualProcessor()
    res = p.normalize("youtube open chesi songs search chey")
    assert res.canonical_command.lower() == "open youtube and search songs"


def test_multilingual_youtube_open_search_click_result_1():
    """Test 6: youtube open chesi songs search chey first result click chey."""
    p = MultilingualProcessor()
    res = p.normalize("youtube open chesi songs search chey first result click chey")
    assert res.canonical_command.lower() == "open youtube and search songs and click result 1"


def test_multilingual_youtube_telugu_script_result_4():
    """Test 7: Telugu script YouTube ఓపెన్ చేసి venky అని search చేసి 4వ result ని click చెయ్యి."""
    p = MultilingualProcessor()
    res = p.normalize("YouTube ఓపెన్ చేసి venky అని search చేసి 4వ result ని click చెయ్యి")
    assert res.canonical_command.lower() == "open youtube and search venky and click result 4"


def test_multilingual_youtube_english_result_4():
    """Test 8: English 'Open YouTube and search venky and click result 4.'."""
    p = MultilingualProcessor()
    res = p.normalize("Open YouTube and search venky and click result 4.")
    assert res.canonical_command.lower() == "open youtube and search venky and click result 4"


def test_multilingual_youtube_mixed_language_result_2():
    """Test 9: Mixed 'YouTube open chesi Python videos search chey and 2nd result click chey'."""
    p = MultilingualProcessor()
    res = p.normalize("YouTube open chesi Python videos search chey and 2nd result click chey")
    assert res.canonical_command.lower() == "open youtube and search python videos and click result 2"


def test_multilingual_multistep_browser_plan_generation():
    """Verify Plan Generation for canonical compound search and result click."""
    p = MultilingualProcessor()
    cmd = "youtube open chesi venky ani search chey 4 result ni click chey"
    norm = p.normalize(cmd)

    provider = RuleBasedProvider()
    tools = ["open_url", "search_website", "click_element", "read_page"]
    plan = provider.create_plan(norm.canonical_command, tools, [])

    tool_names = [s.tool_name for s in plan.steps]
    assert tool_names == ["open_url", "search_website", "click_element", "read_page"]
    search_step = next(s for s in plan.steps if s.tool_name == "search_website")
    assert search_step.arguments.get("query") == "venky"
    click_step = next(s for s in plan.steps if s.tool_name == "click_element")
    assert click_step.arguments.get("target") == "result 4"


def test_multilingual_routing_policy_preservation():
    """Verify Desktop-First vs Explicit Browser routing policies are preserved in Tenglish/Telugu."""
    p = MultilingualProcessor()

    # Desktop first: "youtube open cheyyi" -> "open youtube"
    d1 = p.normalize("youtube open cheyyi")
    assert d1.canonical_command.lower() == "open youtube"

    # Explicit browser: "youtube browser lo open cheyyi" -> "open youtube in browser"
    b1 = p.normalize("youtube browser lo open cheyyi")
    assert b1.canonical_command.lower() == "open youtube in browser"


def test_multilingual_agent_runtime_integration(tmp_path):
    """Verify AgentRuntime transparently processes Tenglish commands through the unified pipeline."""
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    with create_runtime(settings) as runtime:
        with patch.object(runtime.autonomy, "execute_autonomous_goal") as mock_exec:
            mock_exec.return_value = MagicMock(task=MagicMock(state="completed", summary="Opened calculator."))
            runtime.run("calculator open cheyyi")

            # Verify execute_autonomous_goal received normalized canonical command
            mock_exec.assert_called_once_with("open calculator")


def test_multilingual_natural_voice_responses():
    """Verify natural voice response formatting across English, Tenglish, and Telugu script."""
    p = MultilingualProcessor()

    resp_en = p.format_response("Opened Calculator.", LanguageType.ENGLISH)
    resp_teng = p.format_response("Opened Calculator.", LanguageType.TENGLISH)
    resp_tel = p.format_response("Opened Calculator.", LanguageType.TELUGU_SCRIPT)

    assert "Calculator" in resp_en
    assert "chestunnanu" in resp_teng
    assert "చేస్తున్నాను" in resp_tel
