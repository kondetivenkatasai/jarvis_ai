import os

import pytest

from jarvis.application.factory import create_runtime
from jarvis.config import Settings
from jarvis.domain.models import TaskState
from jarvis.tools.builtins import CreateFolderTool, _windows_user_directory


def test_windows_user_directory_resolution() -> None:
    desktop = _windows_user_directory("desktop")
    documents = _windows_user_directory("documents")
    downloads = _windows_user_directory("downloads")

    assert desktop.is_dir() or desktop.parent.is_dir()
    assert documents.is_dir() or documents.parent.is_dir()
    assert downloads.is_dir() or downloads.parent.is_dir()


def test_workspace_tool_path_resolution(tmp_path) -> None:
    tool = CreateFolderTool(workspace_root=tmp_path)

    desktop_path = tool.resolve_path("TestFolder", location="desktop")
    assert desktop_path == _windows_user_directory("desktop") / "TestFolder"

    documents_path = tool.resolve_path("DocFolder", location="documents")
    assert documents_path == _windows_user_directory("documents") / "DocFolder"

    downloads_path = tool.resolve_path("DownFolder", location="downloads")
    assert downloads_path == _windows_user_directory("downloads") / "DownFolder"

    workspace_path = tool.resolve_path("WorkFolder", location="workspace")
    assert workspace_path == tmp_path / "WorkFolder"


def test_agent_creates_folder_on_desktop(tmp_path) -> None:
    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"))
    result = runtime.run("Create a folder called DesktopTest on my desktop.")
    assert result.task.state == TaskState.COMPLETED
    expected = _windows_user_directory("desktop") / "DesktopTest"
    assert expected.is_dir()
    assert result.tool_results[0].data["path"] == str(expected)

    # Clean up test folder created on desktop
    if expected.is_dir():
        expected.rmdir()


def test_agent_creates_folder_in_downloads(tmp_path) -> None:
    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"))
    result = runtime.run("Create a folder called DownloadTest in Downloads.")
    assert result.task.state == TaskState.COMPLETED
    expected = _windows_user_directory("downloads") / "DownloadTest"
    assert expected.is_dir()
    assert result.tool_results[0].data["path"] == str(expected)

    # Clean up test folder created in downloads
    if expected.is_dir():
        expected.rmdir()


def test_agent_creates_folder_in_workspace(tmp_path) -> None:
    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"))
    result = runtime.run("Create a folder called WorkspaceTest in my Jarvis workspace.")
    assert result.task.state == TaskState.COMPLETED
    expected = tmp_path / "WorkspaceTest"
    assert expected.is_dir()
    assert result.tool_results[0].data["path"] == str(expected.resolve())


def test_path_security_boundary_prevents_system_dir(tmp_path) -> None:
    tool = CreateFolderTool(workspace_root=tmp_path)
    if os.name == "nt":
        with pytest.raises(ValueError, match="restricted system directory"):
            tool.resolve_path("C:\\Windows\\System32\\bad_folder", location="explicit")


def test_regression_unspecified_relative_path_defaults_to_workspace(tmp_path) -> None:
    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"))

    # "Create folder Test" -> workspace_root\Test
    res1 = runtime.run("Create folder Test")
    assert res1.task.state == TaskState.COMPLETED
    expected_folder_workspace = (tmp_path / "Test").resolve()
    assert expected_folder_workspace.is_dir()
    assert res1.tool_results[0].data["path"] == str(expected_folder_workspace)

    # "Create folder Test on my desktop" -> actual Desktop\Test
    expected_folder_desktop = (_windows_user_directory("desktop") / "Test").resolve()
    if expected_folder_desktop.is_dir():
        expected_folder_desktop.rmdir()

    res2 = runtime.run("Create folder Test on my desktop")
    assert res2.task.state == TaskState.COMPLETED, f"Task failed: {res2.task.summary}"
    assert expected_folder_desktop.is_dir()
    assert res2.tool_results[0].data["path"] == str(expected_folder_desktop)
    if expected_folder_desktop.is_dir():
        expected_folder_desktop.rmdir()

    # "Create a file called test.py." -> workspace_root\test.py
    res3 = runtime.run("Create a file called test.py.")
    assert res3.task.state == TaskState.COMPLETED
    expected_file_workspace = (tmp_path / "test.py").resolve()
    assert expected_file_workspace.is_file()
    assert res3.tool_results[0].data["path"] == str(expected_file_workspace)

    # "Create test.py on my desktop." -> actual Desktop\test.py
    expected_file_desktop = (_windows_user_directory("desktop") / "test.py").resolve()
    if expected_file_desktop.is_file():
        expected_file_desktop.unlink()

    res4 = runtime.run("Create test.py on my desktop.")
    assert res4.task.state == TaskState.COMPLETED, f"Task failed: {res4.task.summary}"
    assert expected_file_desktop.is_file()
    assert res4.tool_results[0].data["path"] == str(expected_file_desktop)
    if expected_file_desktop.is_file():
        expected_file_desktop.unlink()


