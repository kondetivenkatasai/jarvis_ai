from __future__ import annotations

import re

SENSITIVE_PATTERNS = [
    # API Keys / Tokens
    r"(?i)\b(api[\s_-]?key|secret[\s_-]?key|access[\s_-]?token|auth[\s_-]?token|bearer[\s_-]?token)\b",
    r"\b(sk-[a-zA-Z0-9]{10,})\b",
    r"\b(ghp_[a-zA-Z0-9]{20,})\b",
    r"\b(eyJ[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,}\.[a-zA-Z0-9_-]{10,})\b",  # JWT
    # Passwords & Secrets
    r"(?i)\b(password|passwd|pwd|secret|private[\s_-]?key)\b",
    r"-----BEGIN (RSA|EC|OPENSSH|PRIVATE) KEY-----",
    # Financial / Credit Card
    r"\b(?:4[0-9]{12}(?:[0-9]{3})?|5[1-5][0-9]{14}|3[47][0-9]{13})\b",
]

SENSITIVE_KEY_TERMS = {
    "password", "passwd", "pwd", "api_key", "apikey", "secret", "private_key",
    "access_token", "auth_token", "credit_card", "card_number", "ssn"
}


REJECTION_MESSAGE = "I can't store passwords, API keys, tokens, or other credentials in persistent memory."


def is_sensitive_memory(key: str, value: str) -> tuple[bool, str]:
    """Check if key or value contains sensitive information.

    Returns tuple (is_sensitive: bool, reason_message: str).
    """
    clean_key = key.lower().replace("-", "_").replace(" ", "_").strip()
    clean_val = value.strip()

    # Check key names
    for term in SENSITIVE_KEY_TERMS:
        if term in clean_key:
            return True, REJECTION_MESSAGE

    # Check value patterns
    for pattern in SENSITIVE_PATTERNS:
        if re.search(pattern, clean_val) or re.search(pattern, clean_key):
            return True, REJECTION_MESSAGE

    return False, ""


def redact_sensitive_value(value: str) -> str:
    """Mask potentially sensitive strings to prevent secret leakage in log files or context."""
    if not value:
        return ""
    if len(value) <= 4:
        return "****"
    return value[:2] + "****" + value[-2:]
