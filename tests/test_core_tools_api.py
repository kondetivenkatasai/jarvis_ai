from fastapi.testclient import TestClient

from jarvis.application.factory import create_runtime
from jarvis.config import Settings
from jarvis.domain.models import PermissionLevel, TaskState
from jarvis.ui.server import create_app


def test_first_priority_filesystem_commands(tmp_path) -> None:
    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"))
    folder = runtime.run("Create a folder called JarvisTest.")
    assert folder.task.state == TaskState.COMPLETED
    assert (tmp_path / "JarvisTest").is_dir()

    created = runtime.run("Create test.py.")
    assert created.task.state == TaskState.COMPLETED
    assert (tmp_path / "test.py").is_file()

    read = runtime.run("Read test.py.")
    assert read.task.state == TaskState.COMPLETED
    assert read.tool_results[0].content == ""

    info = runtime.tools.get("get_system_information").execute(runtime.tools.get("get_system_information").parse_arguments({}))
    assert info.success and info.data["system"]
    assert runtime.tools.get("filesystem_read").permission_level == PermissionLevel.READ_ONLY
    assert "execute_safe_command" not in runtime.tools.names()


def test_public_api_and_websocket(tmp_path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    with TestClient(create_app(settings)) as client:
        assert client.get("/health").json()["status"] == "ok"
        assert any(tool["name"] == "create_folder" for tool in client.get("/tools").json())
        reply = client.post("/chat", json={"message": "Create test.py."})
        assert reply.status_code == 200 and reply.json()["success"]
        with client.websocket_connect("/ws") as ws:
            ws.send_json({"command": "Show running applications."})
            events = []
            while True:
                event = ws.receive_json()
                events.append(event["type"])
                if event["type"] == "RESULT":
                    break
            assert "USER_MESSAGE" in events
            assert "RESULT" in events


def test_agent_multistep_file_workflow(tmp_path) -> None:
    runtime = create_runtime(Settings(workspace_root=tmp_path, data_dir=tmp_path / "data"))
    result = runtime.run(
        "Create a folder called JarvisTest, then create hello.py inside it, then write a Hello World program, then read the file and confirm its contents."
    )
    assert result.task.state == TaskState.COMPLETED
    assert len(result.tool_results) == 3
    assert result.tool_results[1].data["content_matches"] is True
    assert result.tool_results[-1].content == 'print("Hello World")'
