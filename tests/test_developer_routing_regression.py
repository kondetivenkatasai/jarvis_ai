from pathlib import Path

from jarvis.application.factory import create_runtime
from jarvis.config import Settings


def test_developer_routing_variations(tmp_path: Path) -> None:
    settings = Settings(workspace_root=tmp_path, data_dir=tmp_path / "data")
    runtime = create_runtime(settings)

    try:
        queries = [
            "Check my Python version.",
            "What's my Python version?",
            "Check my Node.js version.",
            "What's my Node version?",
            "What version of Node do I have?",
            "Check my npm version.",
            "What's my npm version?",
            "Check my Git version.",
            "What's the Git version installed?",
            "Check my Java version.",
            "Check my Docker version.",
            "Inspect my Jarvis project.",
            "Inspect my project.",
            "Check my project.",
            "Show my project structure.",
            "Tell me what type of project this is.",
            "Tell me what type of project my Jarvis project is.",
            "Run the tests.",
            "Run pytest.",
            "Run my test suite.",
            "Check whether my tests pass.",
            "Run project tests.",
            "Show Git status.",
            "Git status.",
            "Show Git diff.",
            "Git diff.",
            "Show recent Git commits.",
            "Show Git log.",
            "Show Git branch.",
            "Git branch.",
        ]

        for q in queries:
            plan = runtime.planner.plan(q, runtime.tools.definitions(), [])
            assert plan.steps is not None
            assert len(plan.steps) >= 1
            tool_name = plan.steps[0].tool_name
            assert tool_name in {
                "get_runtime_versions",
                "inspect_project",
                "run_tests",
                "git_status",
                "git_diff",
                "git_log",
                "git_branch",
                "execute_command",
            }, f"Query '{q}' routed to unexpected tool '{tool_name}'"
    finally:
        runtime.store.close()
