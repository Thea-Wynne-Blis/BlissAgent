"""M3 检索接口与可见性过滤。"""

from __future__ import annotations

from blissagent.system.composition import build_user_service
from tests.rag_support import (
    API,
    USER_PASSWORD,
    create_kb,
    create_user,
    login_headers,
    upload_document,
)

FAQ_MD = "# 退款政策\n\n订单签收后 7 天内可以申请退款。\n\n超过 7 天请走售后流程。\n"


def _login_new(client, username, password=USER_PASSWORD, *, tenant="default"):
    create_user(client, username, password, tenant=tenant)
    return login_headers(client, username, password, tenant=tenant)


def _prepare(client, mock):
    alice = _login_new(client, "alice")
    kb = create_kb(client, alice)
    response = upload_document(client, alice, kb["id"], content=FAQ_MD)
    assert response.status_code == 200, response.text
    return alice, kb


def test_search_returns_visible_document_hits(rag_client):
    client, mock, _settings = rag_client
    alice, kb = _prepare(client, mock)
    response = client.post(
        f"{API}/rag/v1/search",
        json={"question": "退款政策是什么"},
        headers=alice,
    )
    assert response.status_code == 200, response.text
    items = response.json()["data"]["items"]
    assert items
    top = items[0]
    assert top["doc_name"] == "faq.md"
    assert top["knowledge_base_id"] == kb["id"]
    assert "退款" in top["content"]
    assert isinstance(top["score"], (int, float))
    assert top["score"] > 0


def test_search_is_scoped_to_user_visible_knowledge_bases(rag_client):
    client, mock, _settings = rag_client
    _alice, _kb = _prepare(client, mock)

    bob = _login_new(client, "bob")
    before = len(mock.embedding_requests)
    response = client.post(
        f"{API}/rag/v1/search",
        json={"question": "退款政策是什么"},
        headers=bob,
    )
    assert response.status_code == 200
    assert response.json()["data"]["items"] == []
    assert len(mock.embedding_requests) == before

    charlie = _login_new(client, "charlie", tenant="other")
    response = client.post(
        f"{API}/rag/v1/search",
        json={"question": "退款政策是什么"},
        headers=charlie,
    )
    assert response.json()["data"]["items"] == []


def test_deleted_document_is_removed_from_search(rag_client):
    client, mock, _settings = rag_client
    alice, kb = _prepare(client, mock)
    doc_id = client.get(
        f"{API}/knowledge-base/{kb['id']}/documents", headers=alice
    ).json()["data"]["items"][0]["id"]
    first = client.post(
        f"{API}/rag/v1/search",
        json={"question": "退款政策是什么"},
        headers=alice,
    )
    assert first.json()["data"]["items"]

    deleted = client.delete(
        f"{API}/knowledge-base/{kb['id']}/documents/{doc_id}", headers=alice
    )
    assert deleted.status_code == 200, deleted.text
    again = client.post(
        f"{API}/rag/v1/search",
        json={"question": "退款政策是什么"},
        headers=alice,
    )
    assert again.status_code == 200
    assert again.json()["data"]["items"] == []


def test_search_rejects_empty_and_overlong_question(rag_client):
    client, _mock, settings = rag_client
    alice = _login_new(client, "alice")
    response = client.post(
        f"{API}/rag/v1/search", json={"question": "   "}, headers=alice
    )
    assert response.status_code == 400
    assert response.json()["message"] == "问题不能为空"

    settings.rag_max_question_chars = 5
    response = client.post(
        f"{API}/rag/v1/search", json={"question": "123456"}, headers=alice
    )
    assert response.status_code == 400
    assert response.json()["message"] == "问题长度超过限制"


def test_search_without_ai_returns_503(client, admin_user, login):
    headers = {"Authorization": f"Bearer {login()}"}
    kb = create_kb(client, headers)
    response = client.post(
        f"{API}/rag/v1/search", json={"question": "你好"}, headers=headers
    )
    assert kb["id"]
    assert response.status_code == 503
    assert response.json()["message"] == "AI 服务未配置，暂时无法检索"
