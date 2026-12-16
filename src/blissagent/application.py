"""FastAPI 应用装配（组合根）：中间件、异常处理、路由与生命周期。"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI

from blissagent import __version__
from blissagent.common.exception_handlers import register_exception_handlers
from blissagent.common.health import router as health_router
from blissagent.common.logging import configure_logging
from blissagent.common.middleware import RequestIdMiddleware
from blissagent.config import Settings
from blissagent.container import build_container
from blissagent.system import entity as _system_models  # noqa: F401  建表前注册模型
from blissagent.system.api import router as system_router
from blissagent.system.api.deps import build_user_service


def create_app(settings: Settings | None = None) -> FastAPI:
    app_settings = settings or Settings()
    app_settings.validate_runtime()
    configure_logging(app_settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        container = build_container(app_settings)
        try:
            container.database.create_all()
            app.state.container = container
            session = container.database.session()
            try:
                build_user_service(container, session).bootstrap_admin(
                    username=app_settings.bootstrap_admin_username,
                    password=app_settings.bootstrap_admin_password,
                )
            finally:
                session.close()
            yield
        finally:
            container.database.dispose()

    docs_enabled = (
        app_settings.docs_enabled and app_settings.environment != "production"
    )
    app = FastAPI(
        title=app_settings.app_name,
        version=__version__,
        docs_url="/docs" if docs_enabled else None,
        redoc_url=None,
        openapi_url="/openapi.json" if docs_enabled else None,
        lifespan=lifespan,
    )
    app.state.settings = app_settings
    app.add_middleware(RequestIdMiddleware)
    register_exception_handlers(app)
    app.include_router(health_router, prefix=app_settings.api_prefix)
    app.include_router(system_router, prefix=app_settings.api_prefix)
    return app
