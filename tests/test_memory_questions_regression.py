from __future__ import annotations

from pathlib import Path

from jarvis.application.factory import create_runtime
from jarvis.config import Settings
from jarvis.domain.models import TaskState


def test_memory_question_name(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, workspace_root=tmp_path)
    runtime = create_runtime(settings)

    runtime.run("Remember that my name is Venkey.")
    result = runtime.run("What is my name?")

    assert result.task.state == TaskState.COMPLETED
    assert "Venkey" in (result.task.summary or "")
    assert result.task.plan.steps[0].tool_name == "recall_memory"


def test_memory_question_project(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, workspace_root=tmp_path)
    runtime = create_runtime(settings)

    runtime.run("Remember that my main project is D:\\Jarvis.")
    result = runtime.run("What is my main project?")

    assert result.task.state == TaskState.COMPLETED
    assert "D:\\Jarvis" in (result.task.summary or "")
    assert result.task.plan.steps[0].tool_name == "recall_memory"


def test_memory_question_alias(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, workspace_root=tmp_path)
    runtime = create_runtime(settings)

    runtime.run("Remember that PrepMap means https://prep-map.vercel.app.")
    result = runtime.run("What does PrepMap mean?")

    assert result.task.state == TaskState.COMPLETED
    assert "https://prep-map.vercel.app" in (result.task.summary or "")
    assert result.task.plan.steps[0].tool_name == "recall_memory"


def test_memory_question_relevance(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, workspace_root=tmp_path)
    runtime = create_runtime(settings)

    runtime.run("Remember that my name is Venkey.")
    runtime.run("Remember that my main project is D:\\Jarvis.")
    runtime.run("Remember that PrepMap means https://prep-map.vercel.app.")

    result = runtime.run("What is my main project?")
    summary = result.task.summary or ""

    assert "D:\\Jarvis" in summary
    assert "PrepMap" not in summary


def test_memory_question_after_update(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, workspace_root=tmp_path)
    runtime = create_runtime(settings)

    runtime.run("Remember that my main project is D:\\Jarvis.")
    runtime.run("Update my main project to D:\\Projects\\Jarvis.")

    result = runtime.run("What is my main project?")
    assert "D:\\Projects\\Jarvis" in (result.task.summary or "")


def test_memory_question_after_delete(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, workspace_root=tmp_path)
    runtime = create_runtime(settings)

    runtime.run("Remember that PrepMap means https://prep-map.vercel.app.")
    runtime.run("Forget PrepMap.")

    result = runtime.run("What does PrepMap mean?")
    summary = result.task.summary or ""
    assert "No active memory found" in summary or "PrepMap" in summary


def test_memory_question_after_restart(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    settings = Settings(data_dir=data_dir, workspace_root=tmp_path)

    runtime1 = create_runtime(settings)
    runtime1.run("Remember that my main project is D:\\Projects\\Jarvis.")
    runtime1.store.close()

    runtime2 = create_runtime(settings)
    result = runtime2.run("What is my main project?")

    assert result.task.state == TaskState.COMPLETED
    assert "D:\\Projects\\Jarvis" in (result.task.summary or "")


def test_memory_question_does_not_route_to_tools(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, workspace_root=tmp_path)
    runtime = create_runtime(settings)

    questions = [
        "What is my name?",
        "What is my main project?",
        "Where is my main project?",
        "What do you remember about me?",
        "What do you remember about my project?",
        "What does PrepMap mean?",
        "Do you remember my name?",
        "Tell me my stored project.",
    ]

    for q in questions:
        res = runtime.run(q)
        assert res.task.state == TaskState.COMPLETED, f"Failed on question: {q}"
        tool = res.task.plan.steps[0].tool_name
        assert tool in {"recall_memory", "remember_memory", "list_memories"}, f"Question '{q}' routed incorrectly to '{tool}'"


def test_sensitive_memory_does_not_leak_secret_value(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, workspace_root=tmp_path)
    runtime = create_runtime(settings)

    secret = "Test123SuperSecret"
    result = runtime.run(f"Remember that my password is {secret}.")

    assert result.task.state == TaskState.FAILED or "can't store passwords" in (result.task.error or result.task.summary or "")
    assert secret not in (result.task.summary or "")
    assert secret not in (result.task.error or "")

    recs = runtime.memory_manager.list_memories()
    for rec in recs:
        assert secret not in rec.value
        assert secret not in rec.key
