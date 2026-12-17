"""知识库权限判定：可见性之外的创建/管理约束。"""

from __future__ import annotations

from blissagent.common.errors import forbidden, not_found
from blissagent.rag.entity import KnowledgeBase
from blissagent.rag.schema.knowledge import (
    KB_SCOPE_GLOBAL,
    KB_SCOPE_ORGANIZATION,
    KB_SCOPE_PERSONAL,
)
from blissagent.system.constants import Role
from blissagent.system.entity import User


def ensure_can_create_kb(user: User, scope: str) -> None:
    if scope == KB_SCOPE_GLOBAL and user.role != Role.PLATFORM_ADMIN.value:
        raise forbidden("只有平台管理员可以创建全局知识库")
    if scope == KB_SCOPE_ORGANIZATION and user.role != Role.ADMIN.value:
        raise forbidden("只有租户管理员可以创建组织知识库")


def ensure_can_manage_kb(user: User, kb: KnowledgeBase) -> None:
    if kb.scope == KB_SCOPE_GLOBAL:
        if user.role != Role.PLATFORM_ADMIN.value:
            raise forbidden("权限不足")
    elif kb.scope == KB_SCOPE_ORGANIZATION:
        if user.role != Role.ADMIN.value or user.tenant_id != kb.tenant_id:
            raise forbidden("权限不足")
    elif kb.scope == KB_SCOPE_PERSONAL:
        if kb.owner_user_id != user.id:
            raise not_found("知识库不存在")
    else:
        raise forbidden("权限不足")
