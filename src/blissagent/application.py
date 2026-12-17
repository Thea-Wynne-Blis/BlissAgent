"""FastAPI 应用装配（组合根）：中间件、异常处理、路由与生命周期。"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI

from blissagent import __version__
from blissagent.ai.api import router as ai_router
from blissagent.ai.config import load_ai_settings
from blissagent.ai.runtime import AIServices, build_ai_services
from blissagent.common.exception_handlers import register_exception_handlers
from blissagent.common.health import router as health_router
from blissagent.common.logging import configure_logging
from blissagent.common.middleware import RequestIdMiddleware
from blissagent.config import Settings
from blissagent.container import build_container
from blissagent.rag.api import router as rag_router
from blissagent.system import entity as _system_models  # noqa: F401  建表前注册模型
from blissagent.system.api import router as system_router
from blissagent.system.composition import build_user_service


def create_app(
    settings: Settings | None = None, *, ai: AIServices | None = None
) -> FastAPI:
    app_settings = settings or Settings()
    app_settings.validate_runtime()
    ai_settings = (
        ai.settings
        if ai is not None
        else load_ai_settings(app_settings.ai_config_file)
    )
    configure_logging(app_settings, extra_secrets=ai_settings.secret_values())
    owns_ai = ai is None and bool(app_settings.ai_config_file)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        ai_services = ai
        if ai_services is None and owns_ai:
            ai_services = build_ai_services(ai_settings)
        container = build_container(app_settings, ai=ai_services)
        try:
            container.database.create_all()
            app.state.container = container
            with container.database.session_scope() as session:
                build_user_service(container, session).bootstrap_admin(
                    username=app_settings.bootstrap_admin_username,
                    password=app_settings.bootstrap_admin_password,
                )
            yield
        finally:
            if owns_ai and container.ai is not None:
                await container.ai.aclose()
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
    app.include_router(ai_router, prefix=app_settings.api_prefix)
    app.include_router(rag_router, prefix=app_settings.api_prefix)
    return app
