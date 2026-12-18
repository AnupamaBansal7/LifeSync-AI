import logging
import re
from typing import Any, Dict

SENSITIVE_KEYS = {
    "password",
    "new_password",
    "old_password",
    "hashed_password",
    "secret",
    "secret_key",
    "token",
    "access_token",
    "refresh_token",
    "authorization",
    "api_key",
    "openai_api_key",
    "client_secret",
    "cookie",
    "set-cookie",
    "code_verifier",
}

_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)
_SK_RE = re.compile(r"\bsk-[A-Za-z0-9\-_]{10,}\b")


def sanitize_text(text: str) -> str:
    if not text:
        return text
    cleaned = _BEARER_RE.sub(r"\1[REDACTED]", text)
    cleaned = _SK_RE.sub("sk-[REDACTED]", cleaned)
    return cleaned


def sanitize_dict(data: Any, depth: int = 0) -> Any:
    if depth > 6:
        return "[TRUNCATED]"
    if isinstance(data, dict):
        sanitized: Dict[str, Any] = {}
        for k, v in data.items():
            k_low = str(k).lower()
            if k_low in SENSITIVE_KEYS or any(s in k_low for s in ("password", "secret", "token", "api_key")):
                sanitized[k] = "[REDACTED]"
            else:
                sanitized[k] = sanitize_dict(v, depth + 1)
        return sanitized
    if isinstance(data, list):
        return [sanitize_dict(item, depth + 1) for item in data[:50]]
    if isinstance(data, str):
        return sanitize_text(data)
    return data


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
