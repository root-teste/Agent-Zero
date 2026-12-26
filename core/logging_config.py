"""Structured logs: no private content, no secrets."""
import logging
import os
import re
import sys
from datetime import datetime, timezone


_BEARER_VALUE = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]+")
_KEY_VALUE = re.compile(
    r"(?i)(?<![\w-])(?P<key>[\"']?(?:x-api-key|api[_-]?key|authorization|cookie|set-cookie|"
    r"password|passwd|secret|access[_-]?token|refresh[_-]?token|token)[\"']?\s*[:=]\s*)"
    r"(?P<quote>[\"']?)(?P<value>[^\"'\s,;}\]\n\r]+)(?P=quote)"
)


def _mask_key_value(match):
    return f"{match.group('key')}{match.group('quote')}***{match.group('quote')}"


class RedactingFormatter(logging.Formatter):
    """Strip secret patterns from log output to prevent accidental leaks."""

    REDACT_KEYS = ("x-api-key", "authorization", "cookie", "set-cookie", "password", "secret", "token")

    def format(self, record):
        message = super().format(record)
        message = _BEARER_VALUE.sub(lambda match: f"{match.group(1)} ***", message)
        return _KEY_VALUE.sub(_mask_key_value, message)


def setup_logging():
    """Configure logs with LOG_LEVEL from env, output to stderr."""
    level_name = os.getenv("LOG_LEVEL", "INFO").upper()
    level = getattr(logging, level_name, logging.INFO)
    handler = logging.StreamHandler(stream=sys.stderr)
    handler.setFormatter(RedactingFormatter(
        fmt="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
    ))
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)
    for noisy in ("uvicorn.access", "sqlalchemy.engine", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)


def utc_timestamp():
    return datetime.now(timezone.utc).isoformat()


class AuditLogger:
    """Audit events: sensitive operations with minimal context."""

    def __init__(self, name="audit"):
        self._logger = logging.getLogger(name)

    def event(self, action, actor="system", resource=None, status="ok", detail=None):
        payload = {
            "ts": utc_timestamp(),
            "action": action,
            "actor": actor,
            "status": status,
        }
        if resource is not None:
            payload["resource"] = str(resource)[:200]
        if detail is not None:
            payload["detail"] = str(detail)[:200]
        self._logger.info("audit_event %s", payload)


audit = AuditLogger()
