"""HTTP 层通用的请求上下文对象。"""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request


@dataclass(frozen=True, slots=True)
class ClientInfo:
    """一次请求的客户端信息（供审计记录使用）。"""

    ip: str | None
    user_agent: str | None

    @classmethod
    def from_request(cls, request: Request) -> "ClientInfo":
        ip = request.client.host if request.client else None
        user_agent = request.headers.get("user-agent")
        return cls(ip=ip, user_agent=user_agent[:512] if user_agent else None)
