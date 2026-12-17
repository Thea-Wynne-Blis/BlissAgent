"""RAG 检索、v1 SSE 问答、停止与推荐追问。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from blissagent.common.response import ApiResponse
from blissagent.rag.api.deps import (
    get_chat_service,
    get_recommendation_service,
    get_retrieval_service,
)
from blissagent.rag.schema import (
    RagChatRequest,
    RagSearchRequest,
    RagStopRequest,
)
from blissagent.rag.schema.presenters import retrieved_hit_payload
from blissagent.rag.service import (
    RagChatService,
    RecommendationService,
    RetrievalService,
)
from blissagent.rag.service.streaming import (
    SSE_HEADERS,
    SSE_MEDIA_TYPE,
    encode_sse_stream,
)
from blissagent.system.api.deps import get_current_user
from blissagent.system.entity import User

router = APIRouter(tags=["rag"])


@router.post("/rag/v1/search")
async def search(
    payload: RagSearchRequest,
    request: Request,
    user: User = Depends(get_current_user),
    service: RetrievalService = Depends(get_retrieval_service),
) -> ApiResponse:
    hits = await service.search(
        question=payload.question, user=user, top_k=payload.top_k
    )
    return ApiResponse.ok(
        {"items": [retrieved_hit_payload(hit) for hit in hits]}, request=request
    )


@router.post("/rag/v1/chat")
async def chat(
    payload: RagChatRequest,
    user: User = Depends(get_current_user),
    service: RagChatService = Depends(get_chat_service),
) -> StreamingResponse:
    handle = await service.start_chat(
        user=user,
        question=payload.question,
        conversation_id=payload.conversation_id,
    )
    return StreamingResponse(
        encode_sse_stream(handle.stream),
        media_type=SSE_MEDIA_TYPE,
        headers=SSE_HEADERS,
    )


@router.post("/rag/v1/stop")
def stop(
    payload: RagStopRequest,
    request: Request,
    user: User = Depends(get_current_user),
    service: RagChatService = Depends(get_chat_service),
) -> ApiResponse:
    service.stop(user=user, task_id=payload.task_id)
    return ApiResponse.ok({"task_id": payload.task_id}, "已请求取消", request=request)


@router.post("/rag/v1/messages/{message_id}/recommended-questions")
async def recommended_questions(
    message_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    service: RecommendationService = Depends(get_recommendation_service),
) -> ApiResponse:
    items = await service.recommended_questions(user=user, message_id=message_id)
    return ApiResponse.ok({"items": items}, request=request)
