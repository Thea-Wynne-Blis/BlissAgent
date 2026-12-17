"""用户域稳定值定义。"""

from __future__ import annotations

from enum import StrEnum

DEFAULT_TENANT_ID = "default"


class Role(StrEnum):
    """系统角色：user 为普通用户，admin 为租户管理员，platform_admin 为平台管理员。"""

    USER = "user"
    ADMIN = "admin"
    PLATFORM_ADMIN = "platform_admin"

    @classmethod
    def values(cls) -> tuple[str, ...]:
        return tuple(role.value for role in cls)
