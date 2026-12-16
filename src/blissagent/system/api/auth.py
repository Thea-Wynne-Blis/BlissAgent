"""认证与个人账号路由（薄控制器：参数解析 → 用例 → 响应封装）。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from blissagent.common.http import ClientInfo
from blissagent.common.response import ApiResponse
from blissagent.system.api.deps import get_auth_service, get_current_user
from blissagent.system.entity import User
from blissagent.system.schema import LoginRequest, PasswordChangeRequest
from blissagent.system.schema.presenters import user_payload
from blissagent.system.service.auth import AuthService

router = APIRouter(tags=["auth"])


@router.post("/auth/login")
def login(
    payload: LoginRequest,
    request: Request,
    service: AuthService = Depends(get_auth_service),
) -> ApiResponse:
    result = service.login(
        tenant_id=payload.tenant_id,
        username=payload.username,
        password=payload.password,
        client=ClientInfo.from_request(request),
    )
    return ApiResponse.ok(
        {
            "access_token": result.access_token,
            "token_type": "bearer",
            "expires_in": result.expires_in,
            "user": user_payload(result.user),
        },
        request=request,
    )


@router.post("/auth/logout")
def logout(
    request: Request,
    user: User = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
) -> ApiResponse:
    service.logout(user=user, client=ClientInfo.from_request(request))
    return ApiResponse.ok(None, "已退出登录", request=request)


@router.get("/user/me")
def get_me(
    request: Request,
    user: User = Depends(get_current_user),
) -> ApiResponse:
    return ApiResponse.ok(user_payload(user), request=request)


@router.put("/user/password")
def change_my_password(
    payload: PasswordChangeRequest,
    request: Request,
    user: User = Depends(get_current_user),
    service: AuthService = Depends(get_auth_service),
) -> ApiResponse:
    service.change_password(
        user=user,
        current_password=payload.current_password,
        new_password=payload.new_password,
        client=ClientInfo.from_request(request),
    )
    return ApiResponse.ok(None, "口令已修改，请重新登录", request=request)
