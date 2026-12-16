"""健康检查路由。"""

from __future__ import annotations

from fastapi import APIRouter, Request

from blissagent import __version__
from blissagent.common.response import ApiResponse

router = APIRouter(tags=["health"])


@router.get("/health")
def health(request: Request) -> ApiResponse:
    return ApiResponse.ok({"status": "ok", "version": __version__}, request=request)
