"""统一时间来源：数据库时间戳与令牌时间都使用 UTC。"""

from __future__ import annotations

from datetime import UTC, datetime


def utcnow() -> datetime:
    return datetime.now(UTC)
