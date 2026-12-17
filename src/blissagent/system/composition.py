"""用户域应用服务装配：把共享基础设施与请求级事务组合成用例对象。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from blissagent.container import AppContainer
from blissagent.system.repository import TransactionScope
from blissagent.system.service.audit import AuditService
from blissagent.system.service.auth import AuthService
from blissagent.system.service.user import UserService


def build_user_service(container: AppContainer, session: Session) -> UserService:
    tx = TransactionScope(session)
    return UserService(
        tx=tx,
        hasher=container.password_hasher,
        audit=AuditService(tx.audits),
    )


def build_auth_service(container: AppContainer, session: Session) -> AuthService:
    tx = TransactionScope(session)
    return AuthService(
        tx=tx,
        hasher=container.password_hasher,
        tokens=container.token_service,
        throttle=container.login_throttle,
        audit=AuditService(tx.audits),
    )
