from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

from jarvis.application.factory import create_runtime
from jarvis.application.process_manager import ProcessManager
from jarvis.config import Settings
from jarvis.desktop.app_registry import AppRegistry
from jarvis.desktop.launcher import AppLauncher
from jarvis.desktop.manager import DesktopManager
from jarvis.desktop.ui_automation import UIAutomationEngine, UIElementInfo
from jarvis.desktop.vision import DefaultDesktopVisionProvider
from jarvis.desktop.window_manager import WindowInfo, WindowManager
from jarvis.security.permissions import PermissionLevel
from jarvis.tools.desktop import (
    OpenAppInput,
    OpenAppTool,
)


def test_app_registry_resolution() -> None:
    registry = AppRegistry()
    np_path = registry.resolve_application("Notepad")
    assert np_path is not None
    assert np_path.name.lower() in ("notepad.exe", "notepad")

    calc_path = registry.resolve_application("Calculator")
    assert calc_path is not None
    assert "calc" in calc_path.name.lower()

    chrome_path = registry.resolve_application("Google Chrome")
    assert chrome_path is not None
    assert "chrome" in chrome_path.name.lower()


def test_window_manager_operations() -> None:
    wm = WindowManager()
    wm.register_owned_pid(1234)
    wm.register_owned_hwnd(5678)

    assert wm.is_jarvis_owned(5678) is True
    assert wm.is_jarvis_owned(9999, pid=1234) is True
    assert wm.is_jarvis_owned(9999, pid=9999) is False


def test_app_launcher_already_running(tmp_path: Path) -> None:
    registry = AppRegistry()
    wm = WindowManager()
    pm = ProcessManager()
    launcher = AppLauncher(registry, wm, pm)

    mock_win = WindowInfo(hwnd=1001, title="Untitled - Notepad", pid=4321, class_name="Notepad", is_visible=True, is_iconic=False)
    with patch.object(wm, "find_window", return_value=mock_win):
        with patch.object(wm, "focus_window", return_value=True):
            res = launcher.open_application("Notepad")
            assert res["success"] is True
            assert res["already_running"] is True
            assert res["hwnd"] == 1001


def test_app_launcher_fresh_launch(tmp_path: Path) -> None:
    registry = AppRegistry()
    wm = WindowManager()
    pm = ProcessManager()
    launcher = AppLauncher(registry, wm, pm)

    mock_proc = MagicMock()
    mock_proc.pid = 9988

    mock_win = WindowInfo(hwnd=2002, title="Untitled - Notepad", pid=9988, class_name="Notepad", is_visible=True, is_iconic=False)

    with patch.object(wm, "find_window", side_effect=[None, mock_win]):
        with patch.object(pm, "start_process") as mock_start:
            mock_jproc = MagicMock()
            mock_jproc.pid = 9988
            mock_start.return_value = mock_jproc
            with patch.object(wm, "focus_window", return_value=True):
                res = launcher.open_application("Notepad")
                assert res["success"] is True
                assert res["pid"] == 9988
                assert res["hwnd"] == 2002


def test_ui_element_ranking_matrix() -> None:
    engine = UIAutomationEngine()
    # Mock find_elements
    candidates = [
        UIElementInfo(name="Save", control_type="Button", automation_id="save_btn", class_name="Button", is_enabled=True, is_offscreen=False, bounding_rectangle=(10, 10, 50, 30), score=160),
        UIElementInfo(name="Save As", control_type="Button", automation_id="save_as", class_name="Button", is_enabled=True, is_offscreen=False, bounding_rectangle=(10, 40, 50, 60), score=110),
    ]
    with patch.object(engine, "find_elements", return_value=candidates):
        elem, is_ambiguous, msg = engine.resolve_target_element(1001, "Save")
        assert elem is not None
        assert elem.name == "Save"
        assert is_ambiguous is False


def test_ui_element_ambiguity_detection() -> None:
    engine = UIAutomationEngine()
    candidates = [
        UIElementInfo(name="Save File", control_type="Button", automation_id="btn1", class_name="Button", is_enabled=True, is_offscreen=False, bounding_rectangle=(10, 10, 50, 30), score=100),
        UIElementInfo(name="Save Document", control_type="Button", automation_id="btn2", class_name="Button", is_enabled=True, is_offscreen=False, bounding_rectangle=(10, 40, 50, 60), score=98),
    ]
    with patch.object(engine, "find_elements", return_value=candidates):
        elem, is_ambiguous, msg = engine.resolve_target_element(1001, "Save")
        assert elem is None
        assert is_ambiguous is True
        assert "multiple matching controls" in msg


def test_desktop_manager_process_ownership(tmp_path: Path) -> None:
    dm = DesktopManager()
    with patch("subprocess.Popen") as mock_popen:
        mock_proc = MagicMock()
        mock_proc.pid = 7890
        mock_proc.poll.return_value = None
        mock_popen.return_value = mock_proc

        jproc = dm.process_manager.start_process("notepad.exe", tmp_path)
        jproc_id = jproc.process_id

        # User process window
        user_win = WindowInfo(hwnd=3003, title="Everyday Chrome", pid=7777, class_name="Chrome_WidgetWin_1", is_visible=True, is_iconic=False, owner="user")
        with patch.object(dm.window_manager, "find_window", return_value=user_win):
            close_res = dm.close_application("Everyday Chrome")
            assert close_res["success"] is False
            assert "Permission denied" in close_res["message"]

        # Jarvis process close
        with patch.object(dm.process_manager, "stop_process", return_value={"stopped": True}) as mock_stop:
            close_jres = dm.close_application(jproc_id)
            assert close_jres["success"] is True
            mock_stop.assert_called_once_with(jproc_id)

    dm.process_manager.cleanup_all()


def test_vision_fallback_provider() -> None:
    vision = DefaultDesktopVisionProvider()
    shot = vision.capture_screen()
    res = vision.find_target(shot, "Uncertain Button")
    assert res["found"] is False
    assert "no desktop vision provider is configured" in res["message"]


def test_open_app_tool_execution(tmp_path: Path) -> None:
    dm = DesktopManager()
    tool = OpenAppTool(dm)
    assert tool.name == "open_application"
    assert tool.permission_level == PermissionLevel.SAFE

    with patch.object(dm, "open_application", return_value={"success": True, "message": "Opened Notepad successfully.", "pid": 1111}):
        result = tool.execute(OpenAppInput(application_name="Notepad"))
        assert result.success is True
        assert "Opened Notepad successfully" in result.content


def test_runtime_open_notepad_plan(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)

    plan = runtime.planner.plan("Open Notepad and write Hello World.", [], [])
    assert len(plan.steps) >= 2
    assert plan.steps[0].tool_name in ("open_application", "open_app")
    assert plan.steps[1].tool_name in ("type_ui_element", "write_file", "filesystem_write")


def test_runtime_open_calculator_plan(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)

    plan = runtime.planner.plan("Open Calculator and calculate 125 * 25.", [], [])
    assert len(plan.steps) >= 1
    assert any(step.tool_name in ("open_application", "calculator") for step in plan.steps)


def test_calculator_adapter_normalization_and_evaluation() -> None:
    from jarvis.desktop.adapters.base import CalculatorAdapter
    from jarvis.desktop.ui_automation import UIAutomationEngine

    adapter = CalculatorAdapter()
    clean_exp, val = adapter._normalize_expression("125 multiplied by 25")
    assert clean_exp == "125*25"
    assert val == 3125

    mock_ui = MagicMock(spec=UIAutomationEngine)
    mock_ui.wm = MagicMock()
    mock_ui.read_ui_tree.return_value = "Display is 3,125"

    res = adapter.write_content(1001, "125 multiplied by 25", mock_ui)
    assert res["success"] is True
    assert res["result"] == 3125
    assert res["verified"] is True


def test_process_manager_gui_app_preservation() -> None:
    from jarvis.application.process_manager import JarvisProcess, ProcessManager
    pm = ProcessManager()
    with patch("subprocess.Popen") as mock_popen:
        mock_proc = MagicMock()
        mock_proc.pid = 9911
        mock_proc.poll.return_value = None
        mock_popen.return_value = mock_proc

        jproc = pm.start_process("calc.exe", Path.cwd(), is_gui_app=True)
        assert jproc.is_gui_app is True
        assert jproc.owner == "jarvis"

        # User processes are protected
        user_proc = JarvisProcess(process_id="user_1", command="chrome.exe", working_directory=".", pid=8822, start_time="", owner="user")
        pm._processes["user_1"] = user_proc

        stop_res = pm.stop_process("user_1")
        assert stop_res["stopped"] is False
        assert "Permission denied" in stop_res["message"]


def test_calculator_tool_verbal_expression_evaluation() -> None:
    from jarvis.tools.builtins import CalculatorInput, CalculatorTool

    tool = CalculatorTool()
    res = tool.execute(CalculatorInput(expression="calculate 125 multiplied by 25"))
    assert res.success is True
    assert res.content == "3125"
    assert res.data["value"] == 3125


def test_open_folder_tool_execution(tmp_path: Path) -> None:
    from jarvis.desktop.manager import DesktopManager
    from jarvis.tools.desktop import OpenFolderInput, OpenFolderTool

    dm = DesktopManager()
    tool = OpenFolderTool(dm)
    assert tool.name == "open_folder"

    target_dir = tmp_path / "TestFolder"
    target_dir.mkdir()

    with patch.object(dm, "open_folder", return_value={"success": True, "message": f"File Explorer opened folder '{target_dir}'.", "path": str(target_dir)}):
        result = tool.execute(OpenFolderInput(path=str(target_dir)))
        assert result.success is True
        assert "File Explorer opened folder" in result.content


def test_process_running_without_top_window_returns_failure(tmp_path: Path) -> None:
    """Verify that a process running without a top-level window returns failure (no false success)."""
    registry = AppRegistry()
    wm = WindowManager()
    pm = ProcessManager()
    launcher = AppLauncher(registry, wm, pm)

    fake_exe = tmp_path / "bg_app.exe"
    fake_exe.write_text("binary")

    with patch.object(registry, "resolve_application", return_value=fake_exe):
        with patch.object(wm, "list_windows", return_value=[]):
            with patch.object(wm, "find_window", return_value=None):
                with patch.object(pm, "start_process") as mock_start:
                    mock_jproc = MagicMock()
                    mock_jproc.pid = 8888
                    mock_jproc.subprocess_obj = MagicMock()
                    mock_jproc.subprocess_obj.poll.return_value = None  # process is running!
                    mock_start.return_value = mock_jproc

                    res = launcher.open_application("bg_app")
                    assert res["success"] is False
                    assert res["error_code"] == "window_not_found"
                    assert "did not produce a visible application window" in res["message"]


def test_unrelated_chrome_window_does_not_trigger_false_success(tmp_path: Path) -> None:
    """Verify that an existing generic Chrome window is not falsely matched for NXT WAVE."""
    registry = AppRegistry()
    wm = WindowManager()
    pm = ProcessManager()
    launcher = AppLauncher(registry, wm, pm)

    pwa_lnk = tmp_path / "NXT WAVE.lnk"
    pwa_lnk.write_text("shortcut")

    unrelated_win = WindowInfo(hwnd=5005, title="New Tab - Google Chrome", pid=1111, class_name="Chrome_WidgetWin_1", is_visible=True, is_iconic=False)

    with patch.object(registry, "resolve_application", return_value=pwa_lnk):
        with patch.object(wm, "list_windows", return_value=[unrelated_win]):
            with patch.object(wm, "find_window", return_value=unrelated_win):
                with patch.object(pm, "start_process") as mock_start:
                    mock_jproc = MagicMock()
                    mock_jproc.pid = 9999
                    mock_jproc.subprocess_obj = MagicMock()
                    mock_jproc.subprocess_obj.poll.return_value = None
                    mock_start.return_value = mock_jproc

                    res = launcher.open_application("NXT WAVE")
                    # Should NOT match unrelated window and MUST fail if actual NXT WAVE window never appears
                    assert res["success"] is False
                    assert res["error_code"] == "window_not_found"


def test_chrome_pwa_application_window_verification(tmp_path: Path) -> None:
    """Verify that a Chrome PWA window matching title 'NXT WAVE' succeeds when window appears."""
    registry = AppRegistry()
    wm = WindowManager()
    pm = ProcessManager()
    launcher = AppLauncher(registry, wm, pm)

    pwa_lnk = tmp_path / "NXT WAVE.lnk"
    pwa_lnk.write_text("shortcut")

    nxt_win = WindowInfo(hwnd=6006, title="NXT WAVE - Google Chrome", pid=2222, class_name="Chrome_WidgetWin_1", is_visible=True, is_iconic=False)

    with patch.object(registry, "resolve_application", return_value=pwa_lnk):
        # Initial list_windows returns empty, second call returns nxt_win
        with patch.object(wm, "list_windows", side_effect=[[], [nxt_win], [nxt_win]]):
            with patch.object(wm, "find_window", side_effect=[None, nxt_win]):
                with patch.object(pm, "start_process") as mock_start:
                    mock_jproc = MagicMock()
                    mock_jproc.pid = 9999
                    mock_start.return_value = mock_jproc
                    with patch.object(wm, "focus_window", return_value=True):
                        res = launcher.open_application("NXT WAVE")
                        assert res["success"] is True
                        assert res["hwnd"] == 6006
                        assert "NXT WAVE" in res["window_title"]


