"""知识库与文档管理接口。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile

from blissagent.common.http import ClientInfo
from blissagent.common.response import ApiResponse
from blissagent.config import Settings
from blissagent.rag.api.deps import (
    get_document_service,
    get_knowledge_base_service,
    get_settings_dep,
)
from blissagent.rag.api.uploads import read_upload_limited
from blissagent.rag.schema import (
    KnowledgeBaseCreateRequest,
    KnowledgeBaseUpdateRequest,
)
from blissagent.rag.schema.knowledge import KbScope
from blissagent.rag.schema.presenters import (
    chunk_payload,
    document_payload,
    knowledge_base_payload,
)
from blissagent.rag.service import KnowledgeBaseService, KnowledgeDocumentService
from blissagent.system.api.deps import get_current_user
from blissagent.system.entity import User

router = APIRouter(tags=["knowledge"])


@router.get("/knowledge-base")
def list_knowledge_bases(
    request: Request,
    scope: KbScope | None = Query(default=None),
    user: User = Depends(get_current_user),
    service: KnowledgeBaseService = Depends(get_knowledge_base_service),
) -> ApiResponse:
    items = service.list_visible(user=user, scope=scope)
    return ApiResponse.ok(
        {"items": [knowledge_base_payload(kb) for kb in items]}, request=request
    )


@router.post("/knowledge-base")
def create_knowledge_base(
    payload: KnowledgeBaseCreateRequest,
    request: Request,
    user: User = Depends(get_current_user),
    service: KnowledgeBaseService = Depends(get_knowledge_base_service),
) -> ApiResponse:
    kb = service.create(
        user=user, payload=payload, client=ClientInfo.from_request(request)
    )
    return ApiResponse.ok(knowledge_base_payload(kb), request=request)


@router.get("/knowledge-base/{kb_id}")
def get_knowledge_base(
    kb_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    service: KnowledgeBaseService = Depends(get_knowledge_base_service),
) -> ApiResponse:
    kb = service.get_visible(user=user, kb_id=kb_id)
    return ApiResponse.ok(knowledge_base_payload(kb), request=request)


@router.put("/knowledge-base/{kb_id}")
def update_knowledge_base(
    kb_id: str,
    payload: KnowledgeBaseUpdateRequest,
    request: Request,
    user: User = Depends(get_current_user),
    service: KnowledgeBaseService = Depends(get_knowledge_base_service),
) -> ApiResponse:
    kb = service.update(
        user=user,
        kb_id=kb_id,
        payload=payload,
        client=ClientInfo.from_request(request),
    )
    return ApiResponse.ok(knowledge_base_payload(kb), request=request)


@router.delete("/knowledge-base/{kb_id}")
def delete_knowledge_base(
    kb_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    service: KnowledgeBaseService = Depends(get_knowledge_base_service),
) -> ApiResponse:
    service.delete(user=user, kb_id=kb_id, client=ClientInfo.from_request(request))
    return ApiResponse.ok(None, "知识库已删除", request=request)


@router.get("/knowledge-base/{kb_id}/documents")
def list_documents(
    kb_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    service: KnowledgeDocumentService = Depends(get_document_service),
) -> ApiResponse:
    items = service.list_documents(user=user, kb_id=kb_id)
    return ApiResponse.ok(
        {"items": [document_payload(doc) for doc in items]}, request=request
    )


@router.post("/knowledge-base/{kb_id}/documents")
async def upload_document(
    kb_id: str,
    request: Request,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    service: KnowledgeDocumentService = Depends(get_document_service),
    settings: Settings = Depends(get_settings_dep),
) -> ApiResponse:
    try:
        content = await read_upload_limited(
            file, max_bytes=settings.rag_max_upload_bytes
        )
    finally:
        await file.close()
    document = await service.upload_document(
        user=user,
        kb_id=kb_id,
        filename=file.filename or "",
        content=content,
        client=ClientInfo.from_request(request),
    )
    return ApiResponse.ok(document_payload(document), request=request)


@router.get("/knowledge-base/{kb_id}/documents/{document_id}")
def get_document(
    kb_id: str,
    document_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    service: KnowledgeDocumentService = Depends(get_document_service),
) -> ApiResponse:
    document = service.get_document(
        user=user, kb_id=kb_id, document_id=document_id
    )
    return ApiResponse.ok(document_payload(document), request=request)


@router.get("/knowledge-base/{kb_id}/documents/{document_id}/chunks")
def list_document_chunks(
    kb_id: str,
    document_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    service: KnowledgeDocumentService = Depends(get_document_service),
) -> ApiResponse:
    chunks = service.list_chunks(
        user=user, kb_id=kb_id, document_id=document_id
    )
    return ApiResponse.ok(
        {"items": [chunk_payload(chunk) for chunk in chunks]}, request=request
    )


@router.delete("/knowledge-base/{kb_id}/documents/{document_id}")
def delete_document(
    kb_id: str,
    document_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    service: KnowledgeDocumentService = Depends(get_document_service),
) -> ApiResponse:
    service.delete_document(
        user=user,
        kb_id=kb_id,
        document_id=document_id,
        client=ClientInfo.from_request(request),
    )
    return ApiResponse.ok(None, "文档已删除", request=request)
