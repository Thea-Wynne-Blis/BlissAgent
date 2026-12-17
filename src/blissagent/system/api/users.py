"""管理员用户管理路由（薄控制器：参数解析 → 用例 → 响应封装）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from blissagent.common.http import ClientInfo
from blissagent.common.response import ApiResponse
from blissagent.system.api.deps import get_user_service, require_admin
from blissagent.system.entity import User
from blissagent.system.schema import (
    UserCreateRequest,
    UserUpdateRequest,
)
from blissagent.system.schema.presenters import user_payload
from blissagent.system.constants import Role
from blissagent.system.service.user import UserService

router = APIRouter(tags=["users"])


@router.get("/users")
def list_users(
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    keyword: str | None = Query(default=None, max_length=64),
    is_active: bool | None = Query(default=None),
    admin: User = Depends(require_admin),
    service: UserService = Depends(get_user_service),
) -> ApiResponse:
    items, total = service.list_users(
        tenant_id=admin.tenant_id,
        page=page,
        page_size=page_size,
        keyword=keyword,
        is_active=is_active,
    )
    return ApiResponse.ok(
        {
            "items": [user_payload(item) for item in items],
            "total": total,
            "page": page,
            "page_size": page_size,
        },
        request=request,
    )


@router.post("/users")
def create_user(
    payload: UserCreateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    service: UserService = Depends(get_user_service),
) -> ApiResponse:
    created = service.create_user(
        username=payload.username,
        password=payload.password,
        tenant_id=admin.tenant_id,
        role=Role.USER.value,
        avatar=payload.avatar,
        actor=admin,
        client=ClientInfo.from_request(request),
    )
    return ApiResponse.ok(user_payload(created), request=request)


@router.get("/users/{user_id}")
def get_user(
    user_id: str,
    request: Request,
    admin: User = Depends(require_admin),
    service: UserService = Depends(get_user_service),
) -> ApiResponse:
    user = service.get_user(tenant_id=admin.tenant_id, user_id=user_id)
    return ApiResponse.ok(user_payload(user), request=request)


@router.put("/users/{user_id}")
def update_user(
    user_id: str,
    payload: UserUpdateRequest,
    request: Request,
    admin: User = Depends(require_admin),
    service: UserService = Depends(get_user_service),
) -> ApiResponse:
    changes = payload.model_dump(exclude_unset=True)
    updated = service.update_user(
        admin=admin,
        user_id=user_id,
        password=changes.get("password"),
        is_active=changes.get("is_active"),
        avatar=changes.get("avatar"),
        avatar_set="avatar" in changes,
        client=ClientInfo.from_request(request),
    )
    return ApiResponse.ok(user_payload(updated), request=request)


@router.delete("/users/{user_id}")
def delete_user(
    user_id: str,
    request: Request,
    admin: User = Depends(require_admin),
    service: UserService = Depends(get_user_service),
) -> ApiResponse:
    service.delete_user(
        admin=admin,
        user_id=user_id,
        client=ClientInfo.from_request(request),
    )
    return ApiResponse.ok(None, "用户已删除", request=request)
