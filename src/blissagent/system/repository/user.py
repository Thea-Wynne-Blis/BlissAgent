"""用户仓储：只负责 ORM 查询与写入，不提交事务、不包含业务流程。"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from blissagent.common.db import escape_like
from blissagent.system.constants import Role
from blissagent.system.entity import User


class UserRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def get_in_tenant(self, *, tenant_id: str, user_id: str) -> User | None:
        stmt = select(User).where(
            User.id == user_id,
            User.tenant_id == tenant_id,
            User.deleted_at.is_(None),
        )
        return self._session.execute(stmt).scalar_one_or_none()

    def find_by_username(self, *, tenant_id: str, username: str) -> User | None:
        stmt = select(User).where(
            User.tenant_id == tenant_id,
            User.username == username,
            User.deleted_at.is_(None),
        )
        return self._session.execute(stmt).scalar_one_or_none()

    def search(
        self,
        *,
        tenant_id: str,
        page: int,
        page_size: int,
        keyword: str | None = None,
        is_active: bool | None = None,
    ) -> tuple[list[User], int]:
        base = select(User).where(
            User.tenant_id == tenant_id, User.deleted_at.is_(None)
        )
        if keyword:
            pattern = f"%{escape_like(keyword)}%"
            base = base.where(User.username.ilike(pattern, escape="\\"))
        if is_active is not None:
            base = base.where(User.is_active.is_(is_active))
        total = int(
            self._session.execute(
                select(func.count()).select_from(base.subquery())
            ).scalar_one()
        )
        stmt = (
            base.order_by(User.created_at.desc(), User.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        return list(self._session.execute(stmt).scalars().all()), total

    def count_active_admins(self, tenant_id: str) -> int:
        stmt = select(func.count()).select_from(User).where(
            User.tenant_id == tenant_id,
            User.role == Role.ADMIN.value,
            User.is_active.is_(True),
            User.deleted_at.is_(None),
        )
        return int(self._session.execute(stmt).scalar_one())

    def add(self, user: User) -> None:
        self._session.add(user)
