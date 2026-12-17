"""RAG 实体到 API 载荷的转换（最小字段返回）。"""

from __future__ import annotations

from datetime import datetime
from typing import Any


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def knowledge_base_payload(kb: Any) -> dict:
    return {
        "id": kb.id,
        "tenant_id": kb.tenant_id,
        "scope": kb.scope,
        "name": kb.name,
        "description": kb.description,
        "owner_user_id": kb.owner_user_id,
        "created_by": kb.created_by,
        "created_at": _iso(kb.created_at),
        "updated_at": _iso(kb.updated_at),
    }


def document_payload(document: Any) -> dict:
    return {
        "id": document.id,
        "knowledge_base_id": document.knowledge_base_id,
        "doc_name": document.doc_name,
        "file_type": document.file_type,
        "file_size": document.file_size,
        "chunk_count": document.chunk_count,
        "status": document.status,
        "created_by": document.created_by,
        "created_at": _iso(document.created_at),
        "updated_at": _iso(document.updated_at),
    }


def chunk_payload(chunk: Any) -> dict:
    return {
        "id": chunk.id,
        "chunk_index": chunk.chunk_index,
        "content": chunk.content,
        "char_count": chunk.char_count,
    }


def conversation_payload(conversation: Any) -> dict:
    return {
        "id": conversation.id,
        "title": conversation.title,
        "created_at": _iso(conversation.created_at),
        "updated_at": _iso(conversation.updated_at),
    }


def message_payload(message: Any) -> dict:
    return {
        "id": message.id,
        "conversation_id": message.conversation_id,
        "role": message.role,
        "content": message.content,
        "sources": message.sources or [],
        "recommended_questions": message.recommended_questions or [],
        "status": message.status,
        "created_at": _iso(message.created_at),
    }


def retrieved_hit_payload(hit: Any) -> dict:
    return {
        "chunk_id": hit.chunk_id,
        "document_id": hit.document_id,
        "knowledge_base_id": hit.knowledge_base_id,
        "doc_name": hit.doc_name,
        "content": hit.content,
        "score": hit.score,
    }


def source_payload(index: int, hit: Any) -> dict:
    return {
        "index": index,
        "document_id": hit.document_id,
        "knowledge_base_id": hit.knowledge_base_id,
        "doc_name": hit.doc_name,
        "snippet": (hit.content or "")[:200],
    }
