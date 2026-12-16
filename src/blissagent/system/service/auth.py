"""认证应用服务：登录、登出与修改口令（事务边界在本层）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import NoReturn

from blissagent.common.errors import bad_request, too_many, unauthorized
from blissagent.common.http import ClientInfo
from blissagent.common.security import PasswordHasher, TokenService
from blissagent.system.entity import User, utcnow
from blissagent.system.repository import TransactionScope
from blissagent.system.service.audit import AuditService
from blissagent.system.service.throttle import LoginThrottle


@dataclass(frozen=True, slots=True)
class LoginResult:
    user: User
    access_token: str
    expires_in: int


class AuthService:
    def __init__(
        self,
        *,
        tx: TransactionScope,
        hasher: PasswordHasher,
        tokens: TokenService,
        throttle: LoginThrottle,
        audit: AuditService,
    ) -> None:
        self._tx = tx
        self._hasher = hasher
        self._tokens = tokens
        self._throttle = throttle
        self._audit = audit

    def login(
        self,
        *,
        tenant_id: str,
        username: str,
        password: str,
        client: ClientInfo | None = None,
    ) -> LoginResult:
        key = f"{tenant_id}:{username}"
        if self._throttle.is_locked(key):
            raise too_many("登录尝试过于频繁，请稍后再试")

        user = self._tx.users.find_by_username(
            tenant_id=tenant_id, username=username
        )
        if user is None:
            # 与存在用户时保持近似耗时，降低用户名枚举的信号
            self._hasher.verify_dummy(password)
            self._fail_login(
                key=key, tenant_id=tenant_id, username=username, client=client
            )
        if not user.is_active:
            self._hasher.verify(password, user.password_hash)
            self._fail_login(
                key=key, tenant_id=tenant_id, username=username, client=client
            )
        if not self._hasher.verify(password, user.password_hash):
            self._fail_login(
                key=key, tenant_id=tenant_id, username=username, client=client
            )

        self._throttle.reset(key)
        token, expires_in = self._tokens.issue(
            user_id=user.id,
            tenant_id=user.tenant_id,
            role=user.role,
            token_version=user.token_version,
        )
        self._audit.record(
            tenant_id=user.tenant_id,
            action="auth.login",
            resource_type="session",
            resource_id=user.id,
            actor=user,
            client=client,
        )
        self._tx.commit()
        return LoginResult(user=user, access_token=token, expires_in=expires_in)

    def _fail_login(
        self,
        *,
        key: str,
        tenant_id: str,
        username: str,
        client: ClientInfo | None,
    ) -> NoReturn:
        self._throttle.record_failure(key)
        self._audit.record(
            tenant_id=tenant_id,
            action="auth.login",
            resource_type="session",
            result="failure",
            actor_username=username,
            detail={"reason": "invalid_credentials"},
            client=client,
        )
        self._tx.commit()
        raise unauthorized("用户名或口令错误")

    def logout(self, *, user: User, client: ClientInfo | None = None) -> None:
        user.token_version += 1
        self._audit.record(
            tenant_id=user.tenant_id,
            action="auth.logout",
            resource_type="session",
            resource_id=user.id,
            actor=user,
            client=client,
        )
        self._tx.commit()

    def change_password(
        self,
        *,
        user: User,
        current_password: str,
        new_password: str,
        client: ClientInfo | None = None,
    ) -> None:
        if not self._hasher.verify(current_password, user.password_hash):
            raise bad_request("当前口令不正确")
        self._hasher.validate_strength(new_password)
        user.password_hash = self._hasher.hash(new_password)
        user.token_version += 1
        user.updated_at = utcnow()
        self._audit.record(
            tenant_id=user.tenant_id,
            action="user.password_change",
            resource_type="user",
            resource_id=user.id,
            actor=user,
            client=client,
        )
        self._tx.commit()
