"""AI 层管理端只读接口：配置只返回掩码，绝不返回密钥。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from blissagent.common.response import ApiResponse
from blissagent.system.api.deps import get_container, require_admin

router = APIRouter(prefix="/admin/ai", tags=["ai"])


@router.get("/config")
async def get_ai_config(
    request: Request,
    _admin=Depends(require_admin),
) -> ApiResponse:
    container = get_container(request)
    if container.ai is None:
        return ApiResponse.ok({"enabled": False, "config": None}, request=request)
    return ApiResponse.ok(
        {"enabled": True, "config": container.ai.settings.admin_view()},
        request=request,
    )
