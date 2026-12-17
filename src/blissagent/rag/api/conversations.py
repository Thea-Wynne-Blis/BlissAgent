"""RAG v1 会话接口。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from blissagent.common.response import ApiResponse
from blissagent.rag.api.deps import get_conversation_service
from blissagent.rag.schema.presenters import conversation_payload, message_payload
from blissagent.rag.service import ConversationService
from blissagent.system.api.deps import get_current_user
from blissagent.system.entity import User

router = APIRouter(tags=["conversations"])


@router.get("/conversations")
def list_conversations(
    request: Request,
    user: User = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service),
) -> ApiResponse:
    items = service.list_for_user(user=user)
    return ApiResponse.ok(
        {"items": [conversation_payload(item) for item in items]}, request=request
    )


@router.get("/conversations/{conversation_id}/messages")
def list_messages(
    conversation_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service),
) -> ApiResponse:
    messages = service.list_messages(user=user, conversation_id=conversation_id)
    return ApiResponse.ok(
        {"items": [message_payload(message) for message in messages]},
        request=request,
    )


@router.delete("/conversations/{conversation_id}")
def delete_conversation(
    conversation_id: str,
    request: Request,
    user: User = Depends(get_current_user),
    service: ConversationService = Depends(get_conversation_service),
) -> ApiResponse:
    service.delete(user=user, conversation_id=conversation_id)
    return ApiResponse.ok(None, "会话已删除", request=request)
