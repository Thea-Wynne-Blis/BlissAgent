"""知识库文档：权限、持久化、存储与审计（解析与向量化由摄取流水线完成）。"""

from __future__ import annotations

import hashlib

from blissagent.ai.schema import Principal
from blissagent.common.errors import not_found
from blissagent.common.http import ClientInfo
from blissagent.common.ids import new_id
from blissagent.config import Settings
from blissagent.rag import storage
from blissagent.rag.entity import KnowledgeBase, KnowledgeChunk, KnowledgeDocument
from blissagent.rag.entity import utcnow as rag_utcnow
from blissagent.rag.repository import RagTransactionScope
from blissagent.rag.service.ingestion import DocumentIngestion
from blissagent.rag.service.permissions import ensure_can_manage_kb
from blissagent.rag.vector_store import VectorRecord
from blissagent.system.entity import User
from blissagent.system.service.audit import AuditService


class KnowledgeDocumentService:
    def __init__(
        self,
        *,
        tx: RagTransactionScope,
        settings: Settings,
        audit: AuditService,
        ingestion: DocumentIngestion,
    ) -> None:
        self._tx = tx
        self._settings = settings
        self._audit = audit
        self._ingestion = ingestion

    def _get_visible_kb(self, *, user: User, kb_id: str) -> KnowledgeBase:
        kb = self._tx.kbs.get_visible(
            kb_id=kb_id, tenant_id=user.tenant_id, user_id=user.id
        )
        if kb is None:
            raise not_found("知识库不存在")
        return kb

    def _get_managed_kb(self, *, user: User, kb_id: str) -> KnowledgeBase:
        kb = self._get_visible_kb(user=user, kb_id=kb_id)
        ensure_can_manage_kb(user, kb)
        return kb

    def list_documents(self, *, user: User, kb_id: str) -> list[KnowledgeDocument]:
        kb = self._get_visible_kb(user=user, kb_id=kb_id)
        return self._tx.documents.list_by_kb(kb.id)

    def get_document(self, *, user: User, kb_id: str, document_id: str) -> KnowledgeDocument:
        kb = self._get_visible_kb(user=user, kb_id=kb_id)
        document = self._tx.documents.get(
            document_id=document_id, knowledge_base_id=kb.id
        )
        if document is None:
            raise not_found("文档不存在")
        return document

    def list_chunks(
        self, *, user: User, kb_id: str, document_id: str
    ) -> list[KnowledgeChunk]:
        document = self.get_document(
            user=user, kb_id=kb_id, document_id=document_id
        )
        return self._tx.chunks.list_by_document(
            document_id=document.id, knowledge_base_id=document.knowledge_base_id
        )

    async def upload_document(
        self,
        *,
        user: User,
        kb_id: str,
        filename: str,
        content: bytes,
        client: ClientInfo | None = None,
    ) -> KnowledgeDocument:
        kb = self._get_managed_kb(user=user, kb_id=kb_id)
        prepared = await self._ingestion.prepare(
            filename=filename,
            content=content,
            principal=Principal(user_id=user.id, tenant_id=user.tenant_id),
        )
        storage_key = storage.store_file(
            self._settings,
            tenant_id=kb.tenant_id,
            knowledge_base_id=kb.id,
            suffix=prepared.suffix,
            content=content,
        )
        doc_id = new_id()
        now = rag_utcnow()
        document = KnowledgeDocument(
            id=doc_id,
            knowledge_base_id=kb.id,
            tenant_id=kb.tenant_id,
            doc_name=prepared.display_name,
            file_type=prepared.file_type,
            mime_type=prepared.mime_type,
            file_size=len(content),
            content_hash=prepared.content_hash,
            storage_key=storage_key,
            chunk_count=len(prepared.pieces),
            status="ready",
            created_by=user.id,
            created_at=now,
            updated_at=now,
        )
        records: list[VectorRecord] = []
        try:
            self._tx.documents.add(document)
            # Session 关闭了 autoflush，先写入文档行，否则分块的外键检查找不到文档。
            self._tx.flush()
            for index, (piece, embedding) in enumerate(
                zip(prepared.pieces, prepared.embeddings)
            ):
                chunk_id = new_id()
                self._tx.chunks.add(
                    KnowledgeChunk(
                        id=chunk_id,
                        document_id=doc_id,
                        knowledge_base_id=kb.id,
                        tenant_id=kb.tenant_id,
                        chunk_index=index,
                        content=piece,
                        char_count=len(piece),
                        content_hash=hashlib.sha256(
                            piece.encode("utf-8")
                        ).hexdigest(),
                        created_at=now,
                    )
                )
                records.append(
                    VectorRecord(
                        chunk_id=chunk_id,
                        knowledge_base_id=kb.id,
                        document_id=doc_id,
                        tenant_id=kb.tenant_id,
                        embedding=list(embedding),
                    )
                )
            self._tx.vectors.replace_document(
                knowledge_base_id=kb.id, document_id=doc_id, records=records
            )
            self._audit.record(
                tenant_id=kb.tenant_id,
                action="knowledge_document.upload",
                resource_type="knowledge_document",
                client=client,
                actor=user,
                resource_id=doc_id,
                detail={
                    "knowledge_base_id": kb.id,
                    "doc_name": prepared.display_name,
                    "chunk_count": len(prepared.pieces),
                    "file_type": prepared.file_type,
                },
            )
            self._tx.commit()
        except Exception:
            self._tx.rollback()
            storage.delete_file(self._settings, storage_key)
            raise
        return document

    def delete_document(
        self,
        *,
        user: User,
        kb_id: str,
        document_id: str,
        client: ClientInfo | None = None,
    ) -> None:
        kb = self._get_managed_kb(user=user, kb_id=kb_id)
        document = self._tx.documents.get(
            document_id=document_id, knowledge_base_id=kb.id
        )
        if document is None:
            raise not_found("文档不存在")
        self._tx.vectors.delete_document(
            knowledge_base_id=kb.id, document_id=document.id
        )
        self._tx.chunks.delete_by_document(document.id)
        now = rag_utcnow()
        document.deleted_at = now
        document.updated_at = now
        storage_key = document.storage_key
        self._audit.record(
            tenant_id=kb.tenant_id,
            action="knowledge_document.delete",
            resource_type="knowledge_document",
            client=client,
            actor=user,
            resource_id=document.id,
            detail={"knowledge_base_id": kb.id, "doc_name": document.doc_name},
        )
        self._tx.commit()
        storage.delete_file(self._settings, storage_key)
