from pathlib import Path

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Runtime configuration loaded exclusively from environment variables."""

    model_config = SettingsConfigDict(env_file=".env", env_prefix="JARVIS_", extra="ignore")

    model_provider: str = "rule_based"
    model_name: str = "gpt-4.1-mini"
    openai_base_url: str = "https://api.openai.com/v1"
    openai_api_key: SecretStr | None = None
    ollama_base_url: str = "http://127.0.0.1:11434"
    web_search_endpoint: str | None = None
    web_search_api_key: SecretStr | None = None
    workspace_root: Path = Field(default=Path("."))
    data_dir: Path = Field(default=Path("data"))
    server_host: str = "127.0.0.1"
    server_port: int = Field(default=8765, ge=1, le=65535)
    max_agent_steps: int = Field(default=20, ge=1, le=100)
    browser_headless: bool = Field(default=False)
    browser_persistent: bool = Field(default=True)
    browser_mode: str = Field(default="isolated")
    browser_cdp_url: str = Field(default="http://127.0.0.1:9222")
    browser_attach_fallback: bool = Field(default=False)
    browser_cdp_port: int = Field(default=9222)
    browser_daemon_port: int = Field(default=8766)
    browser_timeout: int = Field(default=15000, ge=1000, le=120000)
    browser_max_text: int = Field(default=12000, ge=100, le=100000)
    browser_search_provider: str = Field(default="duckduckgo")
    browser_profile: Path | None = Field(default=Path("data/browser_profile"))
    browser_debug_profile: Path | None = Field(default=Path("data/chrome_debug_profile"))
    browser_screenshots_dir: Path = Field(default=Path("data/screenshots"))
    command_timeout: int = Field(default=180000, ge=1000, le=600000)
    max_stdout: int = Field(default=20000, ge=100, le=500000)
    max_stderr: int = Field(default=20000, ge=100, le=500000)


    @property
    def resolved_workspace_root(self) -> Path:
        return self.workspace_root.resolve()

    @property
    def resolved_data_dir(self) -> Path:
        return self.data_dir.resolve()

    @property
    def resolved_browser_profile(self) -> Path:
        if self.browser_profile is None:
            return (self.resolved_data_dir / "browser_profile").resolve()
        if self.browser_profile.is_absolute():
            return self.browser_profile.resolve()
        return (self.resolved_workspace_root / self.browser_profile).resolve()

    @property
    def resolved_browser_debug_profile(self) -> Path:
        if self.browser_debug_profile is None:
            return (self.resolved_data_dir / "chrome_debug_profile").resolve()
        if self.browser_debug_profile.is_absolute():
            return self.browser_debug_profile.resolve()
        return (self.resolved_workspace_root / self.browser_debug_profile).resolve()

    @property
    def resolved_browser_screenshots_dir(self) -> Path:
        if self.browser_screenshots_dir.is_absolute():
            return self.browser_screenshots_dir.resolve()
        return (self.resolved_workspace_root / self.browser_screenshots_dir).resolve()


