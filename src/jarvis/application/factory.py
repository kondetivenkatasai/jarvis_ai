from jarvis.agents.runtime import AgentRuntime
from jarvis.agents.specialists import AgentRouter
from jarvis.application.background import BackgroundTaskService
from jarvis.application.events import EventBus
from jarvis.application.history import PersistentAssistantState
from jarvis.browser.manager import BrowserManager
from jarvis.config import Settings
from jarvis.memory.memory import ConversationMemory, WorkingMemory
from jarvis.memory.vector_memory import VectorMemoryStore
from jarvis.models.providers import ProviderConfig, create_provider
from jarvis.planning.planner import Planner
from jarvis.security.permissions import ConfirmationRequester, PermissionManager
from jarvis.storage.sqlite import SQLiteStore
from jarvis.tools.browser import (
    ClickElementTool,
    CloseBrowserTool,
    CloseTabTool,
    ExtractLinksTool,
    FindElementTool,
    GetCurrentUrlTool,
    GetPageTitleTool,
    GoBackTool,
    GoForwardTool,
    ListTabsTool,
    OpenBrowserTool,
    OpenNewTabTool,
    OpenUrlTool,
    PressKeyTool,
    ReadPageTool,
    RefreshPageTool,
    ScrollPageTool,
    SwitchTabTool,
    TakePageScreenshotTool,
    TypeTextTool,
)
from jarvis.tools.builtins import (
    CalculatorTool,
    CloseApplicationTool,
    CreateFileTool,
    CreateFolderTool,
    GetSystemInformationTool,
    ListDirectoryTool,
    ListRunningApplicationsTool,
    OpenApplicationTool,
    ReadFileTool,
    RecallMemoryTool,
    SearchFilesTool,
    WebSearchTool,
    WriteFileTool,
)
from jarvis.tools.developer import (
    BuildProjectTool,
    GetRuntimeVersionsTool,
    GitBranchTool,
    GitDiffTool,
    GitLogTool,
    GitStatusTool,
    InspectProjectTool,
    ListJarvisProcessesTool,
    RunTestsTool,
    StartDevServerTool,
    StopJarvisProcessTool,
)
from jarvis.tools.registry import ToolRegistry
from jarvis.tools.terminal import ExecuteCommandTool, ExecutePowerShellTool


def create_runtime(settings: Settings, requester: ConfirmationRequester | None = None) -> AgentRuntime:
    root = settings.resolved_workspace_root
    root.mkdir(parents=True, exist_ok=True)
    store = SQLiteStore(settings.resolved_data_dir / "jarvis.sqlite3")
    provider = create_provider(ProviderConfig(
        kind=settings.model_provider,
        base_url=settings.ollama_base_url if settings.model_provider == "ollama" else settings.openai_base_url,
        api_key=settings.openai_api_key.get_secret_value() if settings.openai_api_key else None,
        model=settings.model_name,
    ))
    registry = ToolRegistry()
    browser_manager = BrowserManager(settings)
    web_api_key = settings.web_search_api_key.get_secret_value() if settings.web_search_api_key else None
    vec_store = VectorMemoryStore(store)
    for tool in [
        CalculatorTool(), ReadFileTool(root), WriteFileTool(root), CreateFileTool(root), CreateFolderTool(root),
        SearchFilesTool(root), ListDirectoryTool(root), OpenApplicationTool(), CloseApplicationTool(),
        ListRunningApplicationsTool(), GetSystemInformationTool(), RecallMemoryTool(vec_store),
        WebSearchTool(settings.web_search_endpoint, web_api_key),
        OpenBrowserTool(browser_manager), CloseBrowserTool(browser_manager), OpenUrlTool(browser_manager),
        GetCurrentUrlTool(browser_manager), GetPageTitleTool(browser_manager), ReadPageTool(browser_manager),
        FindElementTool(browser_manager), ClickElementTool(browser_manager), TypeTextTool(browser_manager),
        PressKeyTool(browser_manager), GoBackTool(browser_manager), GoForwardTool(browser_manager),
        RefreshPageTool(browser_manager), ScrollPageTool(browser_manager), TakePageScreenshotTool(browser_manager),
        ExtractLinksTool(browser_manager), ListTabsTool(browser_manager), SwitchTabTool(browser_manager),
        OpenNewTabTool(browser_manager), CloseTabTool(browser_manager),
        ExecuteCommandTool(settings), ExecutePowerShellTool(settings),
        InspectProjectTool(settings), GetRuntimeVersionsTool(), RunTestsTool(settings),
        BuildProjectTool(settings), StartDevServerTool(settings), ListJarvisProcessesTool(),
        StopJarvisProcessTool(), GitStatusTool(settings), GitDiffTool(settings),
        GitLogTool(settings), GitBranchTool(settings),
    ]:
        registry.register(tool, aliases=getattr(tool, "aliases", None))
    runtime = AgentRuntime(Planner(provider), registry, PermissionManager(requester), ConversationMemory(), WorkingMemory(), store, EventBus(), AgentRouter())
    runtime.max_steps = settings.max_agent_steps
    return runtime



def create_persistent_state(runtime: AgentRuntime) -> PersistentAssistantState:
    """Expose durable state without leaking storage details to UI adapters."""
    return PersistentAssistantState(runtime.orchestrator.vector_store, runtime.store)


def create_background_service(settings: Settings) -> BackgroundTaskService:
    """Create the long-lived local service used by the API/UI process."""
    store = SQLiteStore(settings.resolved_data_dir / "jarvis.sqlite3")
    return BackgroundTaskService(
        lambda confirmed: create_runtime(settings, lambda _: confirmed),
        store,
    )
