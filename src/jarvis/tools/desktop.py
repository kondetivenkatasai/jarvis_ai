from __future__ import annotations

from pydantic import BaseModel, Field

from jarvis.desktop.manager import DesktopManager
from jarvis.security.permissions import PermissionLevel
from jarvis.tools.base import Tool, ToolResult


class OpenAppInput(BaseModel):
    application_name: str = Field(default="", description="Name or alias of application to open (e.g. Notepad, Calculator, VS Code, File Explorer, Chrome).")
    application: str = Field(default="", description="Alias parameter for application name.")

    def get_target(self) -> str:
        return (self.application_name or self.application).strip()


class OpenAppTool(Tool[OpenAppInput]):
    name = "open_application"
    description = "Open a Windows application by natural-language name and verify its window creation."
    input_model = OpenAppInput
    permission_level = PermissionLevel.SAFE
    aliases = ["open_app", "launch_application", "start_app"]

    def __init__(self, manager: DesktopManager) -> None:
        self.manager = manager

    def execute(self, arguments: OpenAppInput) -> ToolResult:
        app_name = arguments.get_target()
        res = self.manager.open_application(app_name)
        if res.get("success"):
            return ToolResult(success=True, content=res["message"], data=res)
        return ToolResult(success=False, content=res["message"], error_code=res.get("error_code", "launch_failed"), data=res)


class CloseAppInput(BaseModel):
    application_name: str = Field(default="", description="Name or window title of application to close.")
    application: str = Field(default="", description="Alias parameter for application name.")

    def get_target(self) -> str:
        return (self.application_name or self.application).strip()


class CloseAppTool(Tool[CloseAppInput]):
    name = "close_application"
    description = "Close an application window safely, respecting process ownership."
    input_model = CloseAppInput
    permission_level = PermissionLevel.CONFIRMATION_REQUIRED
    aliases = ["close_app", "stop_app"]

    def __init__(self, manager: DesktopManager) -> None:
        self.manager = manager

    def execute(self, arguments: CloseAppInput) -> ToolResult:
        app_name = arguments.get_target()
        res = self.manager.close_application(app_name)
        if res.get("success"):
            return ToolResult(success=True, content=res["message"], data=res)
        return ToolResult(success=False, content=res["message"], error_code="close_failed", data=res)


class ListWindowsInput(BaseModel):
    pass


class ListWindowsTool(Tool[ListWindowsInput]):
    name = "list_windows"
    description = "List all visible top-level Windows application windows."
    input_model = ListWindowsInput
    permission_level = PermissionLevel.READ_ONLY
    aliases = ["list_desktop_windows", "find_windows"]

    def __init__(self, manager: DesktopManager) -> None:
        self.manager = manager

    def execute(self, arguments: ListWindowsInput) -> ToolResult:
        wins = self.manager.list_windows()
        formatted = "\n".join(f"[{w['hwnd']}] {w['title']} (PID: {w['pid']}, Owner: {w['owner']})" for w in wins)
        return ToolResult(success=True, content=formatted or "No open windows found.", data={"windows": wins})


class FocusWindowInput(BaseModel):
    target: str = Field(description="Window title, app name, or handle ID to bring to foreground.")


class FocusWindowTool(Tool[FocusWindowInput]):
    name = "focus_window"
    description = "Bring a top-level application window to the foreground."
    input_model = FocusWindowInput
    permission_level = PermissionLevel.SAFE
    aliases = ["activate_window", "bring_window_to_top"]

    def __init__(self, manager: DesktopManager) -> None:
        self.manager = manager

    def execute(self, arguments: FocusWindowInput) -> ToolResult:
        res = self.manager.focus_window(arguments.target)
        return ToolResult(success=res.get("success", False), content=res["message"], data=res)


class ReadAppContentInput(BaseModel):
    application_name: str | None = Field(default=None, description="Optional application name or window title. Defaults to active window.")


class ReadAppContentTool(Tool[ReadAppContentInput]):
    name = "read_app_content"
    description = "Read text content and structured UI elements from a Windows application window."
    input_model = ReadAppContentInput
    permission_level = PermissionLevel.READ_ONLY
    aliases = ["read_application_text", "inspect_app_ui"]

    def __init__(self, manager: DesktopManager) -> None:
        self.manager = manager

    def execute(self, arguments: ReadAppContentInput) -> ToolResult:
        res = self.manager.read_app_content(arguments.application_name)
        if res.get("success"):
            return ToolResult(success=True, content=res["content"], data=res)
        return ToolResult(success=False, content=res.get("message", "Could not read app content."), error_code="read_error", data=res)


class ClickUIElementInput(BaseModel):
    query: str = Field(description="Name, label, or criteria of UI element to click (e.g. 'Save', 'File', 'OK').")
    application_name: str | None = Field(default=None, description="Optional application name or window title.")


class ClickUIElementTool(Tool[ClickUIElementInput]):
    name = "click_ui_element"
    description = "Click a semantic UI element inside a Windows application window."
    input_model = ClickUIElementInput
    permission_level = PermissionLevel.SAFE
    aliases = ["click_app_element", "click_desktop_control"]

    def __init__(self, manager: DesktopManager) -> None:
        self.manager = manager

    def execute(self, arguments: ClickUIElementInput) -> ToolResult:
        res = self.manager.click_ui_element(arguments.query, arguments.application_name)
        if res.get("success"):
            return ToolResult(success=True, content=f"Clicked '{arguments.query}'.", data=res)
        if res.get("ambiguous"):
            return ToolResult(success=False, content=res["message"], error_code="ambiguous_element", data=res)
        return ToolResult(success=False, content=res.get("message", "Could not click element."), error_code="click_failed", data=res)


class TypeUIElementInput(BaseModel):
    text: str = Field(description="Text content to type into the application.")
    target_query: str | None = Field(default=None, description="Optional target field label or control name.")
    application_name: str | None = Field(default=None, description="Optional application name or window title.")


class TypeUIElementTool(Tool[TypeUIElementInput]):
    name = "type_ui_element"
    description = "Type text into an application window or focused text control."
    input_model = TypeUIElementInput
    permission_level = PermissionLevel.SAFE
    aliases = ["type_into_app", "write_app_text"]

    def __init__(self, manager: DesktopManager) -> None:
        self.manager = manager

    def execute(self, arguments: TypeUIElementInput) -> ToolResult:
        res = self.manager.type_ui_element(arguments.text, arguments.target_query, arguments.application_name)
        if res.get("success"):
            return ToolResult(success=True, content=f"Typed '{arguments.text}' into application.", data=res)
        return ToolResult(success=False, content=res.get("message", "Could not type text."), error_code="type_failed", data=res)


class PressKeyInput(BaseModel):
    key_name: str = Field(description="Keyboard key to press (e.g. Enter, Tab, Escape, Backspace).")
    application_name: str | None = Field(default=None, description="Optional application name or window title.")


class PressKeyTool(Tool[PressKeyInput]):
    name = "press_desktop_key"
    description = "Send a single keyboard key press to an application window."
    input_model = PressKeyInput
    permission_level = PermissionLevel.SAFE
    aliases = ["send_desktop_key", "press_app_key"]

    def __init__(self, manager: DesktopManager) -> None:
        self.manager = manager

    def execute(self, arguments: PressKeyInput) -> ToolResult:
        res = self.manager.press_key(arguments.key_name, arguments.application_name)
        if res.get("success"):
            return ToolResult(success=True, content=f"Pressed '{arguments.key_name}'.", data=res)
        return ToolResult(success=False, content=res.get("message", "Could not press key."), error_code="key_failed", data=res)


class HotkeyInput(BaseModel):
    keys: str = Field(description="Key combination (e.g. Ctrl+S, Ctrl+C, Ctrl+V, Alt+F4).")
    application_name: str | None = Field(default=None, description="Optional application name or window title.")


class HotkeyTool(Tool[HotkeyInput]):
    name = "send_hotkey"
    description = "Send a keyboard shortcut or key combination to an application window."
    input_model = HotkeyInput
    permission_level = PermissionLevel.SAFE
    aliases = ["hotkey", "press_hotkey"]

    def __init__(self, manager: DesktopManager) -> None:
        self.manager = manager

    def execute(self, arguments: HotkeyInput) -> ToolResult:
        res = self.manager.hotkey(arguments.keys, arguments.application_name)
        if res.get("success"):
            return ToolResult(success=True, content=f"Sent hotkey '{arguments.keys}'.", data=res)
        return ToolResult(success=False, content=res.get("message", "Could not send hotkey."), error_code="hotkey_failed", data=res)


class TakeDesktopScreenshotInput(BaseModel):
    application_name: str | None = Field(default=None, description="Optional application window to capture.")


class TakeDesktopScreenshotTool(Tool[TakeDesktopScreenshotInput]):
    name = "take_desktop_screenshot"
    description = "Capture a screenshot of an application window or the desktop."
    input_model = TakeDesktopScreenshotInput
    permission_level = PermissionLevel.READ_ONLY
    aliases = ["desktop_screenshot", "screenshot_app"]

    def __init__(self, manager: DesktopManager) -> None:
        self.manager = manager

    def execute(self, arguments: TakeDesktopScreenshotInput) -> ToolResult:
        res = self.manager.take_screenshot(arguments.application_name)
        if res.get("success"):
            return ToolResult(success=True, content=res["description"], data=res)
        return ToolResult(success=False, content=res.get("message", "Could not capture desktop screenshot."), error_code="screenshot_failed", data=res)


class OpenFolderInput(BaseModel):
    path: str = Field(default="", description="Windows directory path to open in File Explorer (e.g. 'D:\\Jarvis', 'C:\\Users\\DELL\\Desktop').")
    folder_path: str = Field(default="", description="Alias parameter for folder path.")

    def get_path(self) -> str:
        return (self.path or self.folder_path).strip()


class OpenFolderTool(Tool[OpenFolderInput]):
    name = "open_folder"
    description = "Open a local directory or folder path in Windows File Explorer and verify navigation."
    input_model = OpenFolderInput
    permission_level = PermissionLevel.SAFE
    aliases = ["explore_folder", "open_directory", "navigate_folder"]

    def __init__(self, manager: DesktopManager) -> None:
        self.manager = manager

    def execute(self, arguments: OpenFolderInput) -> ToolResult:
        folder_path = arguments.get_path()
        res = self.manager.open_folder(folder_path)
        if res.get("success"):
            return ToolResult(success=True, content=res["message"], data=res)
        return ToolResult(success=False, content=res.get("message", "Could not open folder."), error_code=res.get("error_code", "open_folder_failed"), data=res)

