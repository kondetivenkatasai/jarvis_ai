from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote_plus

import httpx

from jarvis.config import Settings


@dataclass
class SearchRequest:
    query: str
    count: int = 10


class SearchProvider(ABC):
    @abstractmethod
    def search(self, request: SearchRequest, browser_manager: Any = None) -> dict[str, Any]:
        """Perform search and return structured result."""


class BrowserSearchProvider(SearchProvider):
    """Browser-based search provider navigating via Playwright with fallback support."""

    def __init__(self, provider_name: str = "duckduckgo") -> None:
        self.provider_name = provider_name.lower().strip()

    def build_url(self, query: str, provider: str | None = None) -> str:
        q = quote_plus(query)
        target_provider = (provider or self.provider_name).lower()
        if target_provider == "google":
            return f"https://www.google.com/search?q={q}"
        if target_provider == "bing":
            return f"https://www.bing.com/search?q={q}"
        if target_provider == "wikipedia":
            return f"https://en.wikipedia.org/w/index.php?search={q}"
        # Default: DuckDuckGo HTML version for high reliability
        return f"https://html.duckduckgo.com/html/?q={q}"

    def search(self, request: SearchRequest, browser_manager: Any = None) -> dict[str, Any]:
        if not browser_manager:
            raise ValueError("BrowserSearchProvider requires an active BrowserManager.")

        primary_url = self.build_url(request.query, self.provider_name)
        res = browser_manager.open_url(primary_url)

        # If primary search (e.g. Google) was anti-bot blocked, try DuckDuckGo as fallback
        if res.get("blocked") and self.provider_name != "duckduckgo":
            fallback_url = self.build_url(request.query, "duckduckgo")
            fb_res = browser_manager.open_url(fallback_url)
            if not fb_res.get("blocked") and fb_res.get("verified"):
                fb_res["fallback_used"] = True
                fb_res["original_provider_blocked"] = self.provider_name
                return fb_res

        return res


class ApiSearchProvider(SearchProvider):
    """JSON HTTP API-based web search provider."""

    def __init__(self, endpoint: str | None, api_key: str | None = None) -> None:
        self.endpoint = endpoint
        self.api_key = api_key

    def search(self, request: SearchRequest, browser_manager: Any = None) -> dict[str, Any]:
        if not self.endpoint:
            return {"success": False, "error_code": "not_configured", "message": "API Web Search endpoint is not configured."}
        try:
            headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
            response = httpx.get(self.endpoint, params={"q": request.query, "count": request.count}, headers=headers, timeout=15)
            response.raise_for_status()
            payload = response.json()
            return {"success": True, "data": payload}
        except (httpx.HTTPError, ValueError) as exc:
            return {"success": False, "error_code": "search_error", "message": f"API Web search failed: {exc}"}


def create_search_provider(settings: Settings) -> SearchProvider:
    """Factory to return configured SearchProvider instance."""
    provider_name = settings.browser_search_provider.lower().strip()
    if provider_name == "api" and settings.web_search_endpoint:
        api_key = settings.web_search_api_key.get_secret_value() if settings.web_search_api_key else None
        return ApiSearchProvider(settings.web_search_endpoint, api_key)
    return BrowserSearchProvider(provider_name)
