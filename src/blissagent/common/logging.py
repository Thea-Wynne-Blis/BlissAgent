"""日志初始化与敏感信息脱敏。"""

from __future__ import annotations

import logging
import re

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
    def __init__(self, secrets: list[str]) -> None:
        super().__init__()
        self._secrets = [secret for secret in secrets if secret]

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        for secret in self._secrets:
            message = message.replace(secret, "***")
        for pattern, replacement in _SECRET_PATTERNS:
            message = pattern.sub(replacement, message)
        record.msg = message
        record.args = ()
        return True


def configure_logging(settings) -> None:
    root = logging.getLogger()
    if getattr(root, "_blissagent_configured", False):
        return
    handler = logging.StreamHandler()
    handler.setFormatter(
        logging.Formatter("%(asctime)s %(levelname)s %(name)s %(message)s")
    )
    secrets = [settings.jwt_secret, settings.bootstrap_admin_password]
    handler.addFilter(SecretRedactionFilter(secrets))
    root.addHandler(handler)
    root.setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access"):
        target = logging.getLogger(name)
        for existing in target.handlers:
            existing.addFilter(SecretRedactionFilter(secrets))
    root._blissagent_configured = True  # type: ignore[attr-defined]
