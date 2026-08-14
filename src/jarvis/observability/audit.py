from __future__ import annotations

import logging
import re
from typing import Any

logger = logging.getLogger("jarvis.audit")

_SECRET_PATTERNS = [
    (r"(?i)(api[_-]?key|secret|password|passwd|auth[_-]?token|bearer)\s*[:=]\s*['\"]?([^\s'\";]{4,})['\"]?", r"\1=[REDACTED]"),
    (r"(?i)(bearer)\s+([a-zA-Z0-9\._\-]{10,})", r"\1 [REDACTED]"),
    (r"sk-[a-zA-Z0-9]{32,}", "[REDACTED_API_KEY]"),
]


def sanitize_secrets(text: str) -> str:
    sanitized = text
    for pattern, repl in _SECRET_PATTERNS:
        try:
            sanitized = re.sub(pattern, repl, sanitized)
        except Exception:
            pass
    return sanitized



def log_audit_event(event_type: str, details: dict[str, Any]) -> None:
    sanitized_details = {k: sanitize_secrets(str(v)) if isinstance(v, str) else v for k, v in details.items()}
    logger.info("AUDIT_EVENT type=%s details=%s", event_type, sanitized_details)
