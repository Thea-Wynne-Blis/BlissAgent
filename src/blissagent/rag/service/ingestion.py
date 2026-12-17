"""文档摄取流水线：校验、解析、分块与 Embedding，不接触存储与数据库。"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Sequence
from dataclasses import dataclass

from blissagent.ai.errors import AIConfigError
from blissagent.ai.runtime import AIServices
from blissagent.ai.schema import Principal
from blissagent.common.errors import (
    bad_request,
    payload_too_large,
    service_unavailable,
)
from blissagent.config import Settings
from blissagent.rag import parsing

_MIME_BY_KIND = {
    "markdown": "text/markdown",
    "text": "text/plain",
    "html": "text/html",
    "csv": "text/csv",
}


@dataclass(frozen=True, slots=True)
class PreparedDocument:
    display_name: str
    suffix: str
    file_type: str
    mime_type: str
    content_hash: str
    pieces: tuple[str, ...]
    embeddings: tuple[tuple[float, ...], ...]


class DocumentIngestion:
    """把上传字节转换为可持久化的文档分块与向量。"""

    def __init__(self, *, settings: Settings, ai: AIServices | None) -> None:
        self._settings = settings
        self._ai = ai

    async def prepare(
        self,
        *,
        filename: str,
        content: bytes,
        principal: Principal,
    ) -> PreparedDocument:
        settings = self._settings
        if len(content) > settings.rag_max_upload_bytes:
            raise payload_too_large("文件大小超过限制")
        if not content:
            raise bad_request("文件内容不能为空")
        display_name, suffix, kind = parsing.validate_upload_filename(filename)
        text = parsing.decode_and_parse(kind=kind, content=content)
        pieces = parsing.split_text(
            text,
            chunk_size=settings.rag_chunk_size,
            overlap=settings.rag_chunk_overlap,
            max_chunks=settings.rag_max_chunks_per_document,
        )
        if not pieces:
            raise bad_request("文件内容为空")
        embeddings = await self._embed(pieces, principal=principal)
        return PreparedDocument(
            display_name=display_name,
            suffix=suffix,
            file_type=kind,
            mime_type=_MIME_BY_KIND.get(kind, "application/octet-stream"),
            content_hash=hashlib.sha256(content).hexdigest(),
            pieces=tuple(pieces),
            embeddings=embeddings,
        )

    async def _embed(
        self, pieces: list[str], *, principal: Principal
    ) -> tuple[tuple[float, ...], ...]:
        ai = self._ai
        if ai is None:
            raise service_unavailable("AI 服务未配置，暂时无法入库")
        try:
            vectors = await ai.embedding.embed(pieces, principal=principal)
        except AIConfigError as exc:
            raise service_unavailable("AI 服务未配置或暂时不可用") from exc
        return _normalize_embeddings(vectors, expected=len(pieces))


def _normalize_embeddings(
    vectors: Sequence[Sequence[object]], *, expected: int
) -> tuple[tuple[float, ...], ...]:
    if len(vectors) != expected:
        raise service_unavailable("Embedding 服务返回异常")
    try:
        numeric = tuple(tuple(float(value) for value in vector) for vector in vectors)
    except (TypeError, ValueError) as exc:
        raise service_unavailable("Embedding 服务返回异常") from exc
    if not numeric:
        raise service_unavailable("Embedding 服务返回异常")
    dimension = len(numeric[0])
    if dimension <= 0 or any(len(vector) != dimension for vector in numeric):
        raise service_unavailable("Embedding 服务返回异常")
    if any(not math.isfinite(value) for vector in numeric for value in vector):
        raise service_unavailable("Embedding 服务返回异常")
    return numeric
