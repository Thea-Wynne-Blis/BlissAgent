"""M3 v1 SSE 问答、会话隔离与推荐追问。"""

from __future__ import annotations

from blissagent.rag.service.tasks import RagTaskState
from tests.rag_support import (
    API,
    USER_PASSWORD,
    create_kb,
    create_user,
    login_headers,
    parse_sse,
    upload_document,
)

FAQ_MD = "# 退款政策\n\n订单签收后 7 天内可以申请退款。\n\n超过 7 天请走售后流程。\n"


def _login_new(client, username, password=USER_PASSWORD, *, tenant="default"):
    create_user(client, username, password, tenant=tenant)
    return login_headers(client, username, password, tenant=tenant)


def _prepare(client):
    alice = _login_new(client, "alice")
    kb = create_kb(client, alice)
    response = upload_document(client, alice, kb["id"], content=FAQ_MD)
    assert response.status_code == 200, response.text
    return alice, kb


def _chat(client, headers, question, conversation_id=None):
    body = {"question": question}
    if conversation_id:
        body["conversation_id"] = conversation_id
    response = client.post(f"{API}/rag/v1/chat", json=body, headers=headers)
    assert response.status_code == 200, response.text
    return response, parse_sse(response.text)


def test_chat_streams_sse_and_persists_messages(rag_client):
    client, mock, _settings = rag_client
    alice, _kb = _prepare(client)
    response = client.post(
        f"{API}/rag/v1/chat",
        json={"question": "退款政策是什么"},
        headers=alice,
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(response.text)
    names = [name for name, _data in events]
    assert names[0] == "meta"
    assert "sources" in names
    assert "message" in names
    assert names[-2:] == ["finish", "done"]

    meta = next(data for name, data in events if name == "meta")
    conversation_id = meta["conversation_id"]
    assistant_id = meta["assistant_message_id"]
    assert conversation_id and assistant_id

    sources = next(data for name, data in events if name == "sources")
    assert sources["items"]
    delta = "".join(
        data.get("content", "") for name, data in events if name == "message"
    )
    assert delta == "根据资料。"
    finish = next(data for name, data in events if name == "finish")
    assert finish == {
        "conversation_id": conversation_id,
        "message_id": assistant_id,
        "status": "completed",
    }

    conversations = client.get(f"{API}/conversations", headers=alice).json()["data"][
        "items"
    ]
    assert [item["id"] for item in conversations] == [conversation_id]
    messages = client.get(
        f"{API}/conversations/{conversation_id}/messages", headers=alice
    ).json()["data"]["items"]
    assert [item["role"] for item in messages] == ["user", "assistant"]
    assert messages[0]["content"] == "退款政策是什么"
    assistant = messages[1]
    assert assistant["id"] == assistant_id
    assert assistant["status"] == "completed"
    assert assistant["content"] == delta
    assert assistant["sources"] == sources["items"]

    chat_request = mock.chat_requests[-1]
    assert chat_request["stream"] is True
    system_message, user_message = chat_request["messages"]
    assert system_message["role"] == "system"
    assert "订单签收后 7 天内可以申请退款" not in system_message["content"]
    assert user_message["role"] == "user"
    assert "订单签收后 7 天内可以申请退款" in user_message["content"]
    assert "<documents>" in user_message["content"]


def test_conversation_isolation_between_users(rag_client):
    client, mock, _settings = rag_client
    alice, _kb = _prepare(client)
    _response, events = _chat(client, alice, "退款政策是什么")
    meta = next(data for name, data in events if name == "meta")
    conversation_id = meta["conversation_id"]
    assistant_id = meta["assistant_message_id"]

    bob = _login_new(client, "bob")
    assert (
        client.get(f"{API}/conversations", headers=bob).json()["data"]["items"] == []
    )
    assert (
        client.get(
            f"{API}/conversations/{conversation_id}/messages", headers=bob
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"{API}/conversations/{conversation_id}", headers=bob
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"{API}/rag/v1/messages/{assistant_id}/recommended-questions",
            headers=bob,
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"{API}/conversations/{conversation_id}/messages", headers=alice
        ).status_code
        == 200
    )
    # 不能复用 _chat 辅助函数：它要求 200，而这里要验证越权请求被 404 拒绝。
    response = client.post(
        f"{API}/rag/v1/chat",
        json={"question": "再问一题", "conversation_id": conversation_id},
        headers=bob,
    )
    assert response.status_code == 404
    assert mock.chat_requests


def test_recommended_questions_are_generated_once_and_cached(rag_client):
    client, mock, _settings = rag_client
    alice, _kb = _prepare(client)
    _response, events = _chat(client, alice, "退款政策是什么")
    meta = next(data for name, data in events if name == "meta")
    assistant_id = meta["assistant_message_id"]
    before = len(mock.chat_requests)

    response = client.post(
        f"{API}/rag/v1/messages/{assistant_id}/recommended-questions",
        headers=alice,
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["items"] == mock.recommended
    assert len(mock.chat_requests) == before + 1
    assert mock.chat_requests[-1].get("response_format") == {"type": "json_object"}

    again = client.post(
        f"{API}/rag/v1/messages/{assistant_id}/recommended-questions",
        headers=alice,
    )
    assert again.json()["data"]["items"] == mock.recommended
    assert len(mock.chat_requests) == before + 1

    messages = client.get(
        f"{API}/conversations/{meta['conversation_id']}/messages", headers=alice
    ).json()["data"]["items"]
    assert messages[-1]["recommended_questions"] == mock.recommended


def test_chat_rejects_overlong_question(rag_client):
    client, _mock, settings = rag_client
    alice = _login_new(client, "alice")
    settings.rag_max_question_chars = 5
    response = client.post(
        f"{API}/rag/v1/chat", json={"question": "123456"}, headers=alice
    )
    assert response.status_code == 400
    assert response.json()["message"] == "问题长度超过限制"
    assert (
        client.get(f"{API}/conversations", headers=alice).json()["data"]["items"] == []
    )


def test_stop_unknown_task_returns_404(rag_client):
    client, _mock, _settings = rag_client
    alice = _login_new(client, "alice")
    response = client.post(
        f"{API}/rag/v1/stop", json={"task_id": "missing-task"}, headers=alice
    )
    assert response.status_code == 404
    assert response.json()["message"] == "任务不存在或已结束"


def test_chat_enforces_concurrency_limit_before_model_call(rag_client):
    client, mock, settings = rag_client
    user = create_user(client, "alice")
    headers = login_headers(client, "alice", USER_PASSWORD)
    tasks = client.app.state.container.rag_tasks
    for _ in range(settings.rag_max_concurrent_questions_per_user):
        tasks.acquire(user.id)
    before = len(mock.chat_requests)

    response = client.post(
        f"{API}/rag/v1/chat", json={"question": "你好"}, headers=headers
    )
    assert response.status_code == 429
    assert response.json()["message"] == "当前回答任务过多，请稍后再试"
    assert len(mock.chat_requests) == before
    assert (
        client.get(f"{API}/conversations", headers=headers).json()["data"]["items"] == []
    )


def test_stop_cannot_cancel_another_users_task(rag_client):
    client, _mock, _settings = rag_client
    alice = create_user(client, "alice")
    create_user(client, "bob")
    bob_headers = login_headers(client, "bob", USER_PASSWORD)
    task = RagTaskState(
        task_id="alice-task",
        tenant_id=alice.tenant_id,
        user_id=alice.id,
        conversation_id="conversation-1",
    )
    client.app.state.container.rag_tasks.register(task)

    response = client.post(
        f"{API}/rag/v1/stop", json={"task_id": "alice-task"}, headers=bob_headers
    )
    assert response.status_code == 404
    assert response.json()["message"] == "任务不存在或已结束"
    assert task.cancel.is_set() is False


def test_chat_without_ai_streams_error_event(client, admin_user, login):
    headers = {"Authorization": f"Bearer {login()}"}
    response = client.post(
        f"{API}/rag/v1/chat", json={"question": "你好"}, headers=headers
    )
    assert response.status_code == 200, response.text
    events = parse_sse(response.text)
    names = [name for name, _data in events]
    assert names == ["meta", "sources", "error", "done"]
    error = next(data for name, data in events if name == "error")
    assert error["message"] == "服务暂时不可用，请稍后再试"

    meta = next(data for name, data in events if name == "meta")
    messages = client.get(
        f"{API}/conversations/{meta['conversation_id']}/messages", headers=headers
    ).json()["data"]["items"]
    assistant = messages[-1]
    assert assistant["status"] == "failed"
    assert assistant["content"] == ""
