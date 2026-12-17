"""用户域的输入约束与校验函数。"""

from __future__ import annotations

import re

from blissagent.common.errors import bad_request
from blissagent.system.constants import Role

USERNAME_PATTERN = r"^[A-Za-z0-9_.-]{3,64}$"
TENANT_PATTERN = r"^[A-Za-z0-9_.-]{1,64}$"
USERNAME_RE = re.compile(USERNAME_PATTERN)
TENANT_RE = re.compile(TENANT_PATTERN)

ADMIN_ROLE = Role.ADMIN.value
PLATFORM_ADMIN_ROLE = Role.PLATFORM_ADMIN.value
USER_ROLE = Role.USER.value
ROLES = frozenset({ADMIN_ROLE, PLATFORM_ADMIN_ROLE, USER_ROLE})


def ensure_username(value: str) -> None:
    if not USERNAME_RE.fullmatch(value):
        raise bad_request("用户名需为 3-64 位字母、数字、下划线、点或短横线")


def ensure_tenant_id(value: str) -> None:
    if not TENANT_RE.fullmatch(value):
        raise bad_request("tenant_id 不合法")


def ensure_role(value: str) -> None:
    if value not in ROLES:
        raise bad_request("角色不合法")
