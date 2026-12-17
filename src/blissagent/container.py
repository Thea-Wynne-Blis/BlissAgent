"""应用容器：启动时装配的基础设施单例。"""

from __future__ import annotations

from dataclasses import dataclass

from blissagent.ai.runtime import AIServices
from blissagent.config import Settings
from blissagent.common.db import Database
from blissagent.common.security import PasswordHasher, TokenService
from blissagent.rag.service.tasks import RagTaskRegistry
from blissagent.system.service import InMemoryLoginThrottle, LoginThrottle


@dataclass(slots=True)
class AppContainer:
    settings: Settings
    database: Database
    password_hasher: PasswordHasher
    token_service: TokenService
    login_throttle: LoginThrottle
    rag_tasks: RagTaskRegistry
    ai: AIServices | None = None


def build_container(
    settings: Settings, *, ai: AIServices | None = None
) -> AppContainer:
    return AppContainer(
        settings=settings,
        database=Database(settings.database_url),
        password_hasher=PasswordHasher(settings.bcrypt_rounds),
        token_service=TokenService(
            secret=settings.jwt_secret,
            algorithm=settings.jwt_algorithm,
            expire_minutes=settings.jwt_expire_minutes,
        ),
        login_throttle=InMemoryLoginThrottle(
            max_failures=settings.login_max_failures,
            lockout_minutes=settings.login_lockout_minutes,
        ),
        rag_tasks=RagTaskRegistry(
            max_active_per_user=settings.rag_max_concurrent_questions_per_user
        ),
        ai=ai,
    )
