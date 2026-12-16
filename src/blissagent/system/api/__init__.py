"""系统域路由聚合。"""

from __future__ import annotations

from fastapi import APIRouter

from blissagent.system.api.auth import router as auth_router
from blissagent.system.api.users import router as users_router

router = APIRouter()
router.include_router(auth_router)
router.include_router(users_router)
