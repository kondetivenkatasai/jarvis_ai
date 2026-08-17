from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import pytest

from jarvis.desktop.app_registry import AppRegistry
from jarvis.models.providers import (
    ModelProviderError,
    RuleBasedProvider,
    extract_open_target_and_mode,
)


def test_extract_open_target_and_mode() -> None:
    assert extract_open_target_and_mode("open youtube") == ("youtube", "auto")
    assert extract_open_target_and_mode("open desktop youtube") == ("youtube", "desktop")
    assert extract_open_target_and_mode("open youtube in browser") == ("youtube", "web")
    assert extract_open_target_and_mode("open youtube website") == ("youtube", "web")
    assert extract_open_target_and_mode("open calculator") == ("calculator", "auto")


def test_routing_scenario_1_desktop_app_exists() -> None:
    mock_registry = MagicMock(spec=AppRegistry)
    mock_registry.resolve_application.side_effect = lambda q: Path("C:/Apps/YouTube.exe") if q == "youtube" else None

    provider = RuleBasedProvider(app_registry=mock_registry)
    tools = ["open_application", "open_url"]

    plan = provider.create_plan("open youtube", tools, [])
    assert len(plan.steps) == 1
    assert plan.steps[0].tool_name == "open_application"
    assert plan.steps[0].arguments["application"] == "youtube"


def test_routing_scenario_2_desktop_app_does_not_exist() -> None:
    mock_registry = MagicMock(spec=AppRegistry)
    mock_registry.resolve_application.return_value = None

    provider = RuleBasedProvider(app_registry=mock_registry)
    tools = ["open_application", "open_url"]

    plan = provider.create_plan("open youtube", tools, [])
    assert len(plan.steps) == 1
    assert plan.steps[0].tool_name == "open_url"
    assert plan.steps[0].arguments["url"] == "https://www.youtube.com"


def test_routing_scenario_3_explicit_desktop() -> None:
    mock_registry = MagicMock(spec=AppRegistry)
    mock_registry.resolve_application.side_effect = lambda q: Path("C:/Apps/YouTube.exe") if q == "youtube" else None

    provider = RuleBasedProvider(app_registry=mock_registry)
    tools = ["open_application", "open_url"]

    plan = provider.create_plan("open desktop youtube", tools, [])
    assert len(plan.steps) == 1
    assert plan.steps[0].tool_name == "open_application"
    assert plan.steps[0].arguments["application"] == "youtube"


def test_routing_scenario_4_explicit_web_in_browser() -> None:
    mock_registry = MagicMock(spec=AppRegistry)
    mock_registry.resolve_application.side_effect = lambda q: Path("C:/Apps/YouTube.exe")

    provider = RuleBasedProvider(app_registry=mock_registry)
    tools = ["open_application", "open_url"]

    plan = provider.create_plan("open youtube in browser", tools, [])
    assert len(plan.steps) == 1
    assert plan.steps[0].tool_name == "open_url"
    assert plan.steps[0].arguments["url"] == "https://www.youtube.com"


def test_routing_scenario_5_explicit_web_website() -> None:
    mock_registry = MagicMock(spec=AppRegistry)
    mock_registry.resolve_application.side_effect = lambda q: Path("C:/Apps/YouTube.exe")

    provider = RuleBasedProvider(app_registry=mock_registry)
    tools = ["open_application", "open_url"]

    plan = provider.create_plan("open youtube website", tools, [])
    assert len(plan.steps) == 1
    assert plan.steps[0].tool_name == "open_url"
    assert plan.steps[0].arguments["url"] == "https://www.youtube.com"


def test_routing_scenario_6_desktop_application_calculator() -> None:
    mock_registry = MagicMock(spec=AppRegistry)
    mock_registry.resolve_application.side_effect = lambda q: Path("C:/Windows/System32/calc.exe") if q in ("calculator", "calc") else None

    provider = RuleBasedProvider(app_registry=mock_registry)
    tools = ["open_application", "open_url"]

    plan = provider.create_plan("open calculator", tools, [])
    assert len(plan.steps) == 1
    assert plan.steps[0].tool_name == "open_application"
    assert plan.steps[0].arguments["application"] == "calculator"


def test_routing_scenario_7_web_only_target_gmail() -> None:
    mock_registry = MagicMock(spec=AppRegistry)
    mock_registry.resolve_application.return_value = None

    provider = RuleBasedProvider(app_registry=mock_registry)
    tools = ["open_application", "open_url"]

    plan = provider.create_plan("open gmail", tools, [])
    assert len(plan.steps) == 1
    assert plan.steps[0].tool_name == "open_url"
    assert plan.steps[0].arguments["url"] == "https://mail.google.com"


def test_routing_scenario_8_github_fallback() -> None:
    # 1. Desktop registered -> DesktopLauncher
    mock_reg_installed = MagicMock(spec=AppRegistry)
    mock_reg_installed.resolve_application.side_effect = lambda q: Path("C:/Apps/GitHubDesktop.exe") if "github" in q else None
    provider_inst = RuleBasedProvider(app_registry=mock_reg_installed)
    plan_inst = provider_inst.create_plan("open github", ["open_application", "open_url"], [])
    assert plan_inst.steps[0].tool_name == "open_application"

    # 2. Desktop not registered -> BrowserManager
    mock_reg_absent = MagicMock(spec=AppRegistry)
    mock_reg_absent.resolve_application.return_value = None
    provider_absent = RuleBasedProvider(app_registry=mock_reg_absent)
    plan_absent = provider_absent.create_plan("open github", ["open_application", "open_url"], [])
    assert plan_absent.steps[0].tool_name == "open_url"
    assert plan_absent.steps[0].arguments["url"] == "https://github.com"


def test_routing_scenario_9_spotify_fallback() -> None:
    # 1. Desktop installed -> DesktopLauncher
    mock_reg_installed = MagicMock(spec=AppRegistry)
    mock_reg_installed.resolve_application.side_effect = lambda q: Path("C:/Apps/Spotify.exe") if "spotify" in q else None
    provider_inst = RuleBasedProvider(app_registry=mock_reg_installed)
    plan_inst = provider_inst.create_plan("open spotify", ["open_application", "open_url"], [])
    assert plan_inst.steps[0].tool_name == "open_application"

    # 2. Desktop absent -> BrowserManager
    mock_reg_absent = MagicMock(spec=AppRegistry)
    mock_reg_absent.resolve_application.return_value = None
    provider_absent = RuleBasedProvider(app_registry=mock_reg_absent)
    plan_absent = provider_absent.create_plan("open spotify", ["open_application", "open_url"], [])
    assert plan_absent.steps[0].tool_name == "open_url"
    assert plan_absent.steps[0].arguments["url"] == "https://open.spotify.com"


def test_routing_scenario_10_unknown_target_failure() -> None:
    mock_registry = MagicMock(spec=AppRegistry)
    mock_registry.resolve_application.return_value = None

    provider = RuleBasedProvider(app_registry=mock_registry)
    tools = ["open_application", "open_url", "web_search"]

    with pytest.raises(ModelProviderError, match="unknown or not installed"):
        provider.create_plan("open xyzrandomapplication123", tools, [])
