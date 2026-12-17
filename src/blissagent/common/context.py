"""请求级上下文。

请求 ID 同时写入 ASGI scope（供需要 Request 对象的组件读取）和 ContextVar
（供无法拿到 Request 的服务层读取），响应模型统一从这两处取值。
"""

from __future__ import annotations

from contextvars import ContextVar, Token

_request_id_var: ContextVar[str | None] = ContextVar("blissagent_request_id", default=None)


def bind_request_id(request_id: str) -> Token[str | None]:
    return _request_id_var.set(request_id)


def reset_request_id(token: Token[str | None]) -> None:
    _request_id_var.reset(token)


def current_request_id() -> str | None:
    return _request_id_var.get()
