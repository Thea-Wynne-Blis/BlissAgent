"""知识库数据访问与可见性过滤。"""

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from blissagent.rag.entity import KnowledgeBase
from blissagent.rag.schema.knowledge import (
    KB_SCOPE_GLOBAL,
    KB_SCOPE_ORGANIZATION,
    KB_SCOPE_PERSONAL,
)


def visible_kb_condition(tenant_id: str, user_id: str):
    """org 按租户、personal 按本人；global 对全部登录用户可见。"""
    return or_(
        KnowledgeBase.scope == KB_SCOPE_GLOBAL,
        and_(
            KnowledgeBase.scope == KB_SCOPE_ORGANIZATION,
            KnowledgeBase.tenant_id == tenant_id,
        ),
        and_(
            KnowledgeBase.scope == KB_SCOPE_PERSONAL,
            KnowledgeBase.tenant_id == tenant_id,
            KnowledgeBase.owner_user_id == user_id,
        ),
    )


class KnowledgeBaseRepository:
    def __init__(self, session: Session) -> None:
        self._session = session

    def add(self, kb: KnowledgeBase) -> None:
        self._session.add(kb)

    def get(self, kb_id: str) -> KnowledgeBase | None:
        stmt = select(KnowledgeBase).where(
            KnowledgeBase.id == kb_id, KnowledgeBase.deleted_at.is_(None)
        )
        return self._session.scalars(stmt).first()

    def get_visible(
        self, *, kb_id: str, tenant_id: str, user_id: str
    ) -> KnowledgeBase | None:
        stmt = select(KnowledgeBase).where(
            KnowledgeBase.id == kb_id,
            KnowledgeBase.deleted_at.is_(None),
            visible_kb_condition(tenant_id, user_id),
        )
        return self._session.scalars(stmt).first()

    def list_visible(
        self, *, tenant_id: str, user_id: str, scope: str | None = None
    ) -> list[KnowledgeBase]:
        stmt = select(KnowledgeBase).where(
            KnowledgeBase.deleted_at.is_(None),
            visible_kb_condition(tenant_id, user_id),
        )
        if scope is not None:
            stmt = stmt.where(KnowledgeBase.scope == scope)
        stmt = stmt.order_by(KnowledgeBase.created_at.desc(), KnowledgeBase.id.desc())
        return list(self._session.scalars(stmt).all())

    def list_visible_ids(self, *, tenant_id: str, user_id: str) -> list[str]:
        stmt = (
            select(KnowledgeBase.id)
            .where(
                KnowledgeBase.deleted_at.is_(None),
                visible_kb_condition(tenant_id, user_id),
            )
            .order_by(KnowledgeBase.created_at.desc(), KnowledgeBase.id.desc())
        )
        return list(self._session.scalars(stmt).all())
