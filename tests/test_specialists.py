from jarvis.agents.specialists import AgentRouter


def test_router_selects_specialist_by_capability() -> None:
    router = AgentRouter()
    assert router.route("read README.md").name == "filesystem"
    assert router.route("search Python documentation").name == "research"
    assert router.route("run terminal command dir").name == "system"
    assert router.route("calculate 2 + 2").name == "general"
