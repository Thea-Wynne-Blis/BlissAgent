"""FastAPI 依赖注入与用例装配。"""

from __future__ import annotations

from collections.abc import Generator
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy.orm import Session

from blissagent.common.errors import forbidden, unauthorized
from blissagent.container import AppContainer
from blissagent.system.composition import build_auth_service, build_user_service
from blissagent.system.constants import Role
from blissagent.system.entity import User
from blissagent.system.repository import UserRepository
from blissagent.system.service.auth import AuthService
from blissagent.system.service.user import UserService


def get_container(request: Request) -> AppContainer:
    return request.app.state.container


def get_db(request: Request) -> Generator[Session, None, None]:
    session = get_container(request).database.session()
    try:
        yield session
    finally:
        session.close()


def get_user_service(
    container: AppContainer = Depends(get_container),
    db: Session = Depends(get_db),
) -> UserService:
    return build_user_service(container, db)


def get_auth_service(
    container: AppContainer = Depends(get_container),
    db: Session = Depends(get_db),
) -> AuthService:
    return build_auth_service(container, db)


def get_current_user(
    authorization: Annotated[str | None, Header()] = None,
    db: Session = Depends(get_db),
    container: AppContainer = Depends(get_container),
) -> User:
    if not authorization:
        raise unauthorized()
    value = authorization.strip()
    token = value[7:].strip() if value.lower().startswith("bearer ") else value
    if not token:
        raise unauthorized()
    payload = container.token_service.decode(token)
    user = UserRepository(db).get_in_tenant(
        tenant_id=payload.tenant_id, user_id=payload.user_id
    )
    if (
        user is None
        or not user.is_active
        or user.token_version != payload.token_version
    ):
        raise unauthorized("登录状态无效或已过期")
    return user


def require_admin(
    user: Annotated[User, Depends(get_current_user)],
) -> User:
    if user.role != Role.ADMIN.value:
        raise forbidden("权限不足")
    return user


def require_platform_admin(
    user: Annotated[User, Depends(get_current_user)],
) -> User:
    if user.role != Role.PLATFORM_ADMIN.value:
        raise forbidden("权限不足")
    return user
