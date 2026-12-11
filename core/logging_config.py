"""Structured logs: no private content, no secrets."""
import logging
import os
import sys
from datetime import datetime, timezone


class RedactingFormatter(logging.Formatter):
    """Strip secret patterns from log output to prevent accidental leaks."""

    REDACT_KEYS = ("x-api-key", "authorization", "cookie", "set-cookie")

    def format(self, record):
        message = super().format(record)
        for key in self.REDACT_KEYS:
            lower_msg = message.lower()
            idx = 0
            while True:
                pos = lower_msg.find(key, idx)
                if pos < 0:
                    break
                after = pos + len(key)
                if after < len(message) and message[after] in ("=", ":"):
                    sep = after + 1
                    end = sep
                    while end < len(message) and message[end] not in (" ", ",", ";", "\n", "\r", "\t", "}", "]"):
                        end += 1
                    value = message[sep:end]
                    if len(value) > 4:
                        message = message[:sep] + "***" + message[end:]
                        idx = sep + 3
                    else:
                        idx = end
                else:
                    idx = after
        return message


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
