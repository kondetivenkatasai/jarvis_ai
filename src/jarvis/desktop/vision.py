from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any

logger = logging.getLogger("jarvis.desktop.vision")

try:
    from PIL import Image, ImageGrab  # type: ignore
except ImportError:
    ImageGrab = None
    Image = None


class DesktopVisionProvider(ABC):
    """Abstract interface for desktop screenshot capture and vision fallback."""

    @abstractmethod
    def capture_screen(self, bounds: tuple[int, int, int, int] | None = None) -> Any:
        """Capture screenshot of whole screen or specific bounding rectangle."""

    @abstractmethod
    def find_target(self, image: Any, target_description: str) -> dict[str, Any]:
        """Locate target UI element in screenshot using visual model."""

    @abstractmethod
    def describe_screen(self, image: Any) -> str:
        """Provide natural-language summary of visual desktop state."""


class DefaultDesktopVisionProvider(DesktopVisionProvider):
    """Provider-independent default implementation handling screenshot capture and vision fallback."""

    def capture_screen(self, bounds: tuple[int, int, int, int] | None = None) -> Any:
        if not ImageGrab:
            return None
        try:
            return ImageGrab.grab(bbox=bounds)
        except Exception as exc:
            logger.warning("Error capturing screenshot: %s", exc)
            return None

    def find_target(self, image: Any, target_description: str) -> dict[str, Any]:
        logger.info("DESKTOP_VISION_USED target=%s", target_description)
        return {
            "found": False,
            "target": target_description,
            "error_code": "no_vision_provider",
            "message": "I couldn't identify that control because no desktop vision provider is configured.",
        }

    def describe_screen(self, image: Any) -> str:
        if image is None:
            return "Screen capture unavailable."
        return f"Desktop screenshot captured ({image.size[0]}x{image.size[1]} pixels)."
