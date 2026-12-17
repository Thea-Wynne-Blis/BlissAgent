"""知识库应用服务。"""

from __future__ import annotations

from blissagent.common.errors import bad_request, not_found
from blissagent.common.http import ClientInfo
from blissagent.common.ids import new_id
from blissagent.config import Settings
from blissagent.rag import storage
from blissagent.rag.entity import KnowledgeBase
from blissagent.rag.entity import utcnow as rag_utcnow
from blissagent.rag.repository import RagTransactionScope
from blissagent.rag.schema.knowledge import (
    KB_SCOPE_PERSONAL,
    KnowledgeBaseCreateRequest,
    KnowledgeBaseUpdateRequest,
)
from blissagent.rag.service.permissions import ensure_can_create_kb, ensure_can_manage_kb
from blissagent.system.entity import User
from blissagent.system.service.audit import AuditService


class KnowledgeBaseService:
    def __init__(
        self, *, tx: RagTransactionScope, audit: AuditService, settings: Settings
    ) -> None:
        self._tx = tx
        self._audit = audit
        self._settings = settings

    def create(
        self,
        *,
        user: User,
        payload: KnowledgeBaseCreateRequest,
        client: ClientInfo | None = None,
    ) -> KnowledgeBase:
        scope = payload.scope
        ensure_can_create_kb(user, scope)
        name = payload.name.strip()
        if not name:
            raise bad_request("知识库名称不能为空")
        now = rag_utcnow()
        kb = KnowledgeBase(
            id=new_id(),
            tenant_id=user.tenant_id,
            scope=scope,
            name=name,
            description=payload.description.strip(),
            owner_user_id=user.id if scope == KB_SCOPE_PERSONAL else None,
            created_by=user.id,
            created_at=now,
            updated_at=now,
        )
        self._tx.kbs.add(kb)
        self._audit.record(
            tenant_id=user.tenant_id,
            action="knowledge_base.create",
            resource_type="knowledge_base",
            client=client,
            actor=user,
            resource_id=kb.id,
            detail={"name": name, "scope": scope},
        )
        self._tx.commit()
        return kb

    def list_visible(
        self, *, user: User, scope: str | None = None
    ) -> list[KnowledgeBase]:
        return self._tx.kbs.list_visible(
            tenant_id=user.tenant_id, user_id=user.id, scope=scope
        )

    def get_visible(self, *, user: User, kb_id: str) -> KnowledgeBase:
        kb = self._tx.kbs.get_visible(
            kb_id=kb_id, tenant_id=user.tenant_id, user_id=user.id
        )
        if kb is None:
            raise not_found("知识库不存在")
        return kb

    def update(
        self,
        *,
        user: User,
        kb_id: str,
        payload: KnowledgeBaseUpdateRequest,
        client: ClientInfo | None = None,
    ) -> KnowledgeBase:
        kb = self.get_visible(user=user, kb_id=kb_id)
        ensure_can_manage_kb(user, kb)
        fields: list[str] = []
        if payload.name is not None:
            name = payload.name.strip()
            if not name:
                raise bad_request("知识库名称不能为空")
            kb.name = name
            fields.append("name")
        if payload.description is not None:
            kb.description = payload.description.strip()
            fields.append("description")
        kb.updated_at = rag_utcnow()
        self._audit.record(
            tenant_id=kb.tenant_id,
            action="knowledge_base.update",
            resource_type="knowledge_base",
            client=client,
            actor=user,
            resource_id=kb.id,
            detail={"fields": fields},
        )
        self._tx.commit()
        return kb

    def delete(
        self, *, user: User, kb_id: str, client: ClientInfo | None = None
    ) -> None:
        kb = self.get_visible(user=user, kb_id=kb_id)
        ensure_can_manage_kb(user, kb)
        self._tx.vectors.delete_knowledge_base(kb.id)
        self._tx.chunks.delete_by_kb(kb.id)
        self._tx.documents.delete_by_kb(kb.id)
        now = rag_utcnow()
        kb.deleted_at = now
        kb.updated_at = now
        self._audit.record(
            tenant_id=kb.tenant_id,
            action="knowledge_base.delete",
            resource_type="knowledge_base",
            client=client,
            actor=user,
            resource_id=kb.id,
            detail={"name": kb.name, "scope": kb.scope},
        )
        self._tx.commit()
        storage.delete_knowledge_base_files(
            self._settings, tenant_id=kb.tenant_id, knowledge_base_id=kb.id
        )
