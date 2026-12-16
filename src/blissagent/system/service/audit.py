"""审计服务：把审计事件落到审计仓储（不提交事务，由用例统一提交）。"""

from __future__ import annotations

from blissagent.common.http import ClientInfo
from blissagent.common.ids import new_id
from blissagent.system.entity import AuditLog, User, utcnow
from blissagent.system.repository import AuditRepository


class AuditService:
    def __init__(self, repository: AuditRepository) -> None:
        self._repository = repository

    def record(
        self,
        *,
        tenant_id: str,
        action: str,
        resource_type: str,
        client: ClientInfo | None = None,
        actor: User | None = None,
        actor_username: str | None = None,
        resource_id: str | None = None,
        result: str = "success",
        detail: dict | None = None,
    ) -> None:
        username = actor.username if actor is not None else actor_username
        self._repository.add(
            AuditLog(
                id=new_id(),
                tenant_id=tenant_id,
                actor_user_id=actor.id if actor is not None else None,
                actor_username=(username[:64] if username else None),
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                result=result,
                detail=detail,
                ip=client.ip if client else None,
                user_agent=(
                    client.user_agent[:512] if client and client.user_agent else None
                ),
                created_at=utcnow(),
            )
        )
