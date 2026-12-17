"""日志初始化与敏感信息脱敏。"""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Iterable

_SECRET_PATTERNS = (
    (re.compile(r"(?i)\b(sk|key|token|secret)[-_][A-Za-z0-9_\-]{8,}"), r"\1-***"),
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]+"), "Bearer ***"),
    (
        re.compile(
            r"eyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"
        ),
        "***",
    ),
)


class SecretRedactionFilter(logging.Filter):
    def __init__(self, secrets: Iterable[str]) -> None:
        super().__init__()
        self._lock = threading.Lock()
        self._secrets: list[str] = []
        self.add_secrets(secrets)

    def add_secrets(self, secrets: Iterable[str]) -> None:
        with self._lock:
            for secret in secrets:
                if secret and secret not in self._secrets:
                    self._secrets.append(secret)

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        with self._lock:
            secrets = tuple(self._secrets)
        for secret in secrets:
            message = message.replace(secret, "***")
        for pattern, replacement in _SECRET_PATTERNS:
            message = pattern.sub(replacement, message)
        record.msg = message
        record.args = ()
        return True


def configure_logging(settings, *, extra_secrets: Iterable[str] = ()) -> None:
    root = logging.getLogger()
    secrets = [
        settings.jwt_secret,
        settings.bootstrap_admin_password,
        *extra_secrets,
    ]
    if getattr(root, "_blissagent_configured", False):
        for redactor in getattr(root, "_blissagent_filters", []):
            redactor.add_secrets(secrets)
        return
    handler = logging.StreamHandler()
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    )
    filters: list[SecretRedactionFilter] = []
    handler_redactor = SecretRedactionFilter(secrets)
    handler.addFilter(handler_redactor)
    filters.append(handler_redactor)
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        target = logging.getLogger(name)
        for existing in target.handlers:
            redactor = SecretRedactionFilter(secrets)
            existing.addFilter(redactor)
            filters.append(redactor)
    root._blissagent_configured = True  # type: ignore[attr-defined]
    root._blissagent_filters = filters  # type: ignore[attr-defined]
