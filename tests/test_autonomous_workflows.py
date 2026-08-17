import json
import subprocess
from pathlib import Path

from jarvis.application.factory import create_runtime
from jarvis.config import Settings
from jarvis.domain.models import TaskState


def test_autonomous_multi_agent_developer_browser_workflow(tmp_path: Path) -> None:
    # Setup mock node project
    pkg_data = {
        "name": "mock-react-app",
        "scripts": {"dev": "python -m http.server 8000", "build": "echo built", "test": "echo tests passed"},
        "devDependencies": {"vite": "^5.0.0"},
    }

    (tmp_path / "package.json").write_text(json.dumps(pkg_data), encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text('[project]\nname = "mock-app"\n', encoding="utf-8")
    (tmp_path / "index.html").write_text("<h1>Mock React App</h1>", encoding="utf-8")
    subprocess.run(["git", "init"], cwd=tmp_path, capture_output=True, check=True)


    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data", browser_headless=True)
    runtime = create_runtime(settings, requester=lambda _: True)


    try:
        # Request autonomous multi-agent developer + browser task
        res = runtime.run("Inspect my React project, run the tests, start it, open it in the browser, and check whether it works.")

        assert res.task.state == TaskState.COMPLETED
        assert res.task.plan is not None
        assert len(res.task.plan.steps) == 5

        # Check specialist agent assignments
        agents = [s.agent for s in res.task.plan.steps]
        assert "developer" in agents
        assert "browser" in agents
    finally:
        try:
            runtime.run("Close the browser.")
        except Exception:
            pass
        from jarvis.application.process_manager import ProcessManager

        ProcessManager().cleanup_all()
        runtime.shutdown()


def test_autonomous_windows_developer_workflow(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)

    try:
        res = runtime.run(
            "Create a folder called JarvisTest, then create hello.py inside it, then write a Hello World program, then read the file and confirm its contents."
        )

        assert res.task.state == TaskState.COMPLETED
        assert (tmp_path / "JarvisTest" / "hello.py").is_file()
    finally:
        runtime.shutdown()
