"""用户管理应用服务：创建、查询、更新、删除与引导管理员。"""

from __future__ import annotations

import logging

from sqlalchemy.exc import IntegrityError

from blissagent.common.errors import bad_request, conflict, not_found
from blissagent.common.http import ClientInfo
from blissagent.common.ids import new_id
from blissagent.common.security import PasswordHasher
from blissagent.system.constants import DEFAULT_TENANT_ID, Role
from blissagent.system.entity import User, utcnow
from blissagent.system.repository import TransactionScope
from blissagent.system.schema.validators import (
    ADMIN_ROLE,
    ensure_role,
    ensure_tenant_id,
    ensure_username,
)
from blissagent.system.service.audit import AuditService

logger = logging.getLogger(__name__)


class UserService:
    def __init__(
        self,
        *,
        tx: TransactionScope,
        hasher: PasswordHasher,
        audit: AuditService,
    ) -> None:
        self._tx = tx
        self._hasher = hasher
        self._audit = audit

    def create_user(
        self,
        *,
        username: str,
        password: str,
        tenant_id: str = DEFAULT_TENANT_ID,
        role: str = Role.USER.value,
        avatar: str | None = None,
        is_active: bool = True,
        actor: User | None = None,
        client: ClientInfo | None = None,
    ) -> User:
        ensure_username(username)
        ensure_tenant_id(tenant_id)
        ensure_role(role)
        self._hasher.validate_strength(password)
        if (
            self._tx.users.find_by_username(tenant_id=tenant_id, username=username)
            is not None
        ):
            raise conflict("用户名已存在")
        user = User(
            id=new_id(),
            tenant_id=tenant_id,
            username=username,
            password_hash=self._hasher.hash(password),
            role=role,
            is_active=is_active,
            token_version=1,
            avatar=avatar,
        )
        self._tx.users.add(user)
        if actor is not None:
            self._audit.record(
                tenant_id=actor.tenant_id,
                action="user.create",
                resource_type="user",
                resource_id=user.id,
                actor=actor,
                detail={"username": user.username},
                client=client,
            )
        try:
            self._tx.commit()
        except IntegrityError as exc:
            self._tx.rollback()
            raise conflict("用户名已存在") from exc
        return user

    def list_users(
        self,
        *,
        tenant_id: str,
        page: int,
        page_size: int,
        keyword: str | None = None,
        is_active: bool | None = None,
    ) -> tuple[list[User], int]:
        return self._tx.users.search(
            tenant_id=tenant_id,
            page=page,
            page_size=page_size,
            keyword=keyword,
            is_active=is_active,
        )

    def get_user(self, *, tenant_id: str, user_id: str) -> User:
        user = self._tx.users.get_in_tenant(tenant_id=tenant_id, user_id=user_id)
        if user is None:
            raise not_found("用户不存在")
        return user

    def update_user(
        self,
        *,
        admin: User,
        user_id: str,
        password: str | None = None,
        is_active: bool | None = None,
        avatar: str | None = None,
        avatar_set: bool = False,
        client: ClientInfo | None = None,
    ) -> User:
        target = self.get_user(tenant_id=admin.tenant_id, user_id=user_id)
        if target.id == admin.id and password is not None:
            raise bad_request("请使用修改口令接口")
        if is_active is False and target.id == admin.id:
            raise bad_request("不能停用自己的账号")
        if (
            is_active is False
            and target.role == ADMIN_ROLE
            and target.is_active
            and self._tx.users.count_active_admins(target.tenant_id) <= 1
        ):
            raise bad_request("至少保留一名可用的管理员")

        changed_fields: list[str] = []
        if password is not None:
            self._hasher.validate_strength(password)
            target.password_hash = self._hasher.hash(password)
            target.token_version += 1
            changed_fields.append("password")
        if is_active is not None:
            target.is_active = is_active
            changed_fields.append("is_active")
        if avatar_set:
            target.avatar = avatar
            changed_fields.append("avatar")
        target.updated_at = utcnow()

        self._audit.record(
            tenant_id=admin.tenant_id,
            action="user.update",
            resource_type="user",
            resource_id=target.id,
            actor=admin,
            detail={"fields": sorted(changed_fields)},
            client=client,
        )
        self._tx.commit()
        return target

    def delete_user(
        self,
        *,
        admin: User,
        user_id: str,
        client: ClientInfo | None = None,
    ) -> User:
        target = self.get_user(tenant_id=admin.tenant_id, user_id=user_id)
        if target.id == admin.id:
            raise bad_request("不能删除自己的账号")
        if (
            target.role == ADMIN_ROLE
            and target.is_active
            and self._tx.users.count_active_admins(target.tenant_id) <= 1
        ):
            raise bad_request("至少保留一名可用的管理员")
        now = utcnow()
        target.deleted_at = now
        target.is_active = False
        target.token_version += 1
        target.updated_at = now

        self._audit.record(
            tenant_id=admin.tenant_id,
            action="user.delete",
            resource_type="user",
            resource_id=target.id,
            actor=admin,
            detail={"username": target.username},
            client=client,
        )
        self._tx.commit()
        return target

    def bootstrap_admin(self, *, username: str, password: str) -> None:
        username = username.strip()
        if not username and not password:
            return
        if not username or not password:
            logger.warning("引导管理员配置不完整，已跳过")
            return
        if self._tx.users.find_by_username(
            tenant_id=DEFAULT_TENANT_ID, username=username
        ):
            return
        self.create_user(
            username=username,
            password=password,
            tenant_id=DEFAULT_TENANT_ID,
            role=ADMIN_ROLE,
        )
        logger.info("已创建引导管理员 username=%s", username)
