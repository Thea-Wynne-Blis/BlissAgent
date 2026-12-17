"""RAG 路由聚合。"""

from fastapi import APIRouter

from blissagent.rag.api import conversations, knowledge, rag

router = APIRouter()
router.include_router(knowledge.router)
router.include_router(conversations.router)
router.include_router(rag.router)
