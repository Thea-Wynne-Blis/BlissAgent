"""RAG 测试公共构造：MockTransport、用户与 SSE 辅助。"""

from __future__ import annotations

import asyncio
import json
import math
from dataclasses import dataclass, field

import httpx
import pytest
from fastapi.testclient import TestClient

from blissagent.ai.config import EmbeddingConfig, ModelCandidate
from blissagent.ai.runtime import build_ai_services
from blissagent.application import create_app
from blissagent.system.composition import build_user_service
from tests.ai_support import make_settings

API = "/api/ragent"
USER_PASSWORD = "User-pass-123"  # gitleaks:allow
ADMIN_PASSWORD = "Admin-pass-123"  # gitleaks:allow
PLATFORM_PASSWORD = "Platform-pass-123"  # gitleaks:allow
EMBEDDING_DIM = 8


def fake_embedding(text: str) -> list[float]:
    """字符模 8 的 bag-of-chars 向量：同主题文本自然获得较高余弦相似度。"""
    vector = [0.0] * EMBEDDING_DIM
    for char in text.lower():
        if not char.isspace():
            vector[ord(char) % EMBEDDING_DIM] += 1.0
    if not any(vector):
        vector[0] = 1.0
    norm = math.sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector]


@dataclass
class RagAIMock:
    embedding_requests: list[list[str]] = field(default_factory=list)
    chat_requests: list[dict] = field(default_factory=list)
    fail_embeddings: bool = False
    chat_reply: str = "根据知识库内容，退款需要在 7 天内申请。"
    recommended: list[str] = field(
        default_factory=lambda: ["如何申请退款？", "退款多久到账？", "退款需要什么材料？"]
    )

    def handler(self, request: httpx.Request) -> httpx.Response:
        if self.fail_embeddings and request.url.path.endswith("/embeddings"):
            return httpx.Response(500, json={"error": {"code": "server_error"}})
        try:
            body = json.loads(request.content.decode("utf-8")) if request.content else {}
        except ValueError:
            return httpx.Response(400, json={"error": {"code": "bad_request"}})
        if request.url.path.endswith("/embeddings"):
            texts = [str(item) for item in body.get("input", [])]
            self.embedding_requests.append(texts)
            data = [
                {"index": index, "embedding": fake_embedding(text)}
                for index, text in enumerate(texts)
            ]
            return httpx.Response(
                200,
                json={"data": data, "usage": {"prompt_tokens": 1, "total_tokens": 1}},
            )
        if request.url.path.endswith("/chat/completions"):
            self.chat_requests.append(body)
            if body.get("stream"):
                chunks = [
                    {"choices": [{"delta": {"content": "根据"}, "finish_reason": None}]},
                    {"choices": [{"delta": {"content": "资料。"}, "finish_reason": None}]},
                    {
                        "choices": [{"delta": {}, "finish_reason": "stop"}],
                        "usage": {
                            "prompt_tokens": 4,
                            "completion_tokens": 2,
                            "total_tokens": 6,
                        },
                    },
                ]
                text = "".join(
                    f"data: {json.dumps(chunk, ensure_ascii=False)}\n\n"
                    for chunk in chunks
                ) + "data: [DONE]\n\n"
                return httpx.Response(
                    200,
                    content=text.encode("utf-8"),
                    headers={"content-type": "text/event-stream"},
                )
            content = (
                json.dumps(self.recommended, ensure_ascii=False)
                if body.get("response_format")
                else self.chat_reply
            )
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "message": {"role": "assistant", "content": content},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {
                        "prompt_tokens": 4,
                        "completion_tokens": 2,
                        "total_tokens": 6,
                    },
                },
            )
        return httpx.Response(404, json={"error": {"code": "not_found"}})


def build_rag_ai(mock: RagAIMock | None = None):
    mock = mock or RagAIMock()
    embedding = EmbeddingConfig(
        default_model="e1",
        candidates=[
            ModelCandidate(
                id="e1", provider="p1", model="emb", dimension=EMBEDDING_DIM
            )
        ],
    )
    ai_settings = make_settings(embedding=embedding)
    client = httpx.AsyncClient(transport=httpx.MockTransport(mock.handler))
    ai = build_ai_services(ai_settings, http_client=client)
    return ai, mock, client


@pytest.fixture()
def rag_ai():
    ai, mock, _client = build_rag_ai()
    yield ai, mock
    asyncio.run(ai.aclose())


@pytest.fixture()
def rag_client(settings, rag_ai):
    ai, mock = rag_ai
    app = create_app(settings, ai=ai)
    with TestClient(app) as client:
        yield client, mock, settings


def create_user(client, username, password=USER_PASSWORD, *, role="user", tenant="default"):
    container = client.app.state.container
    session = container.database.session()
    try:
        return build_user_service(container, session).create_user(
            username=username,
            password=password,
            tenant_id=tenant,
            role=role,
        )
    finally:
        session.close()


def login_headers(client, username, password=USER_PASSWORD, tenant="default"):
    response = client.post(
        f"{API}/auth/login",
        json={"username": username, "password": password, "tenant_id": tenant},
    )
    assert response.status_code == 200, response.text
    token = response.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


def create_kb(client, headers, *, name="测试知识库", scope="personal"):
    response = client.post(
        f"{API}/knowledge-base", json={"name": name, "scope": scope}, headers=headers
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def upload_document(client, headers, kb_id, *, content, filename="faq.md"):
    data = content if isinstance(content, bytes) else content.encode("utf-8")
    return client.post(
        f"{API}/knowledge-base/{kb_id}/documents",
        headers=headers,
        files={"file": (filename, data, "text/markdown")},
    )


def parse_sse(text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    for block in text.replace("\r\n", "\n").split("\n\n"):
        if not block.strip():
            continue
        event = None
        data = None
        for line in block.splitlines():
            if line.startswith("event: "):
                event = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if event is not None:
            events.append((event, data if data is not None else {}))
    return events
