"""M3 知识库可见性、管理与文档上传。"""

from __future__ import annotations

from pathlib import Path

from tests.rag_support import (
    ADMIN_PASSWORD,
    API,
    PLATFORM_PASSWORD,
    USER_PASSWORD,
    create_kb,
    create_user,
    login_headers,
    upload_document,
)

FAQ_MD = "# 退款政策\n\n订单签收后 7 天内可以申请退款。\n\n超过 7 天请走售后流程。\n"


def _login_new(
    client, username, password=USER_PASSWORD, *, role="user", tenant="default"
):
    create_user(client, username, password, role=role, tenant=tenant)
    return login_headers(client, username, password, tenant=tenant)


def test_personal_kb_is_visible_only_to_owner(rag_client):
    client, _mock, _settings = rag_client
    alice = _login_new(client, "alice")
    bob = _login_new(client, "bob")

    kb = create_kb(client, alice, name="Alice 的库")
    assert kb["scope"] == "personal"
    assert kb["owner_user_id"]

    listed = client.get(f"{API}/knowledge-base", headers=alice).json()["data"]["items"]
    assert [item["id"] for item in listed] == [kb["id"]]

    bob_list = client.get(f"{API}/knowledge-base", headers=bob).json()["data"]["items"]
    assert bob_list == []
    assert (
        client.get(f"{API}/knowledge-base/{kb['id']}", headers=bob).status_code == 404
    )
    assert (
        client.put(
            f"{API}/knowledge-base/{kb['id']}",
            json={"name": "改名"},
            headers=bob,
        ).status_code
        == 404
    )
    assert (
        client.delete(f"{API}/knowledge-base/{kb['id']}", headers=bob).status_code
        == 404
    )
    assert (
        client.get(f"{API}/knowledge-base/{kb['id']}", headers=alice).status_code == 200
    )
    assert (
        client.delete(f"{API}/knowledge-base/{kb['id']}", headers=alice).status_code
        == 200
    )
    assert (
        client.get(f"{API}/knowledge-base/{kb['id']}", headers=alice).status_code == 404
    )


def test_scope_creation_and_management_roles(rag_client):
    client, _mock, _settings = rag_client
    alice = _login_new(client, "alice")
    admin = _login_new(client, "admin_one", ADMIN_PASSWORD, role="admin")
    platform = _login_new(
        client, "platform_one", PLATFORM_PASSWORD, role="platform_admin"
    )

    assert (
        client.post(
            f"{API}/knowledge-base",
            json={"name": "组织库", "scope": "organization"},
            headers=alice,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{API}/knowledge-base",
            json={"name": "全局库", "scope": "global"},
            headers=alice,
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{API}/knowledge-base",
            json={"name": "全局库", "scope": "global"},
            headers=admin,
        ).status_code
        == 403
    )

    org = create_kb(client, admin, name="组织库", scope="organization")
    shared = create_kb(client, platform, name="全局库", scope="global")

    visible = {
        item["id"]
        for item in client.get(
            f"{API}/knowledge-base", headers=alice
        ).json()["data"]["items"]
    }
    assert {org["id"], shared["id"]} <= visible

    assert (
        client.put(
            f"{API}/knowledge-base/{org['id']}",
            json={"description": "x"},
            headers=alice,
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"{API}/knowledge-base/{shared['id']}",
            json={"description": "x"},
            headers=admin,
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"{API}/knowledge-base/{org['id']}",
            json={"description": "x"},
            headers=platform,
        ).status_code
        == 403
    )
    assert (
        client.put(
            f"{API}/knowledge-base/{shared['id']}",
            json={"description": "平台维护"},
            headers=platform,
        ).status_code
        == 200
    )


def test_organization_kb_is_tenant_scoped(rag_client):
    client, _mock, _settings = rag_client
    admin_one = _login_new(client, "admin_one", ADMIN_PASSWORD, role="admin")
    admin_two = _login_new(
        client, "admin_two", ADMIN_PASSWORD, role="admin", tenant="other"
    )
    kb = create_kb(client, admin_one, name="组织库", scope="organization")
    assert (
        client.get(f"{API}/knowledge-base/{kb['id']}", headers=admin_two).status_code
        == 404
    )
    assert (
        client.get(f"{API}/knowledge-base", headers=admin_two).json()["data"]["items"]
        == []
    )


def test_upload_parses_chunks_embeds_and_persists(rag_client):
    client, mock, settings = rag_client
    alice = _login_new(client, "alice")
    kb = create_kb(client, alice)

    response = upload_document(client, alice, kb["id"], content=FAQ_MD)
    assert response.status_code == 200, response.text
    document = response.json()["data"]
    assert document["doc_name"] == "faq.md"
    assert document["file_type"] == "markdown"
    assert document["chunk_count"] >= 1
    assert document["status"] == "ready"
    assert mock.embedding_requests

    chunks = client.get(
        f"{API}/knowledge-base/{kb['id']}/documents/{document['id']}/chunks",
        headers=alice,
    ).json()["data"]["items"]
    assert chunks
    assert "退款" in "".join(item["content"] for item in chunks)

    docs = client.get(
        f"{API}/knowledge-base/{kb['id']}/documents", headers=alice
    ).json()["data"]["items"]
    assert [item["id"] for item in docs] == [document["id"]]

    stored = list(Path(settings.rag_upload_dir).rglob("*.md"))
    assert len(stored) == 1
    assert stored[0].read_text(encoding="utf-8") == FAQ_MD


def test_upload_rejects_invalid_type_binary_and_oversize(rag_client):
    client, _mock, settings = rag_client
    alice = _login_new(client, "alice")
    kb = create_kb(client, alice)

    assert (
        upload_document(
            client, alice, kb["id"], filename="evil.exe", content="MZ...\n"
        ).status_code
        == 400
    )
    assert (
        upload_document(
            client, alice, kb["id"], filename="fake.txt", content=b"%PDF-1.7\n..."
        ).status_code
        == 400
    )

    settings.rag_max_upload_bytes = 32
    assert (
        upload_document(client, alice, kb["id"], content=FAQ_MD).status_code == 413
    )
    docs = client.get(
        f"{API}/knowledge-base/{kb['id']}/documents", headers=alice
    ).json()["data"]["items"]
    assert docs == []


def test_upload_neutralizes_path_traversal_name(rag_client):
    client, _mock, settings = rag_client
    alice = _login_new(client, "alice")
    kb = create_kb(client, alice)
    response = upload_document(
        client,
        alice,
        kb["id"],
        filename="../../outside.md",
        content="# 标题\n\n这是一段内容。\n",
    )
    assert response.status_code == 200, response.text
    assert response.json()["data"]["doc_name"] == "outside.md"
    root = Path(settings.rag_upload_dir).resolve()
    stored = list(root.rglob("*.md"))
    assert len(stored) == 1
    assert stored[0].resolve().is_relative_to(root)


def test_upload_embedding_failure_keeps_no_document(rag_client):
    client, mock, settings = rag_client
    alice = _login_new(client, "alice")
    kb = create_kb(client, alice)
    mock.fail_embeddings = True
    response = upload_document(client, alice, kb["id"], content=FAQ_MD)
    assert response.status_code == 503
    assert response.json()["message"] == "大模型调用失败，请稍后再试"
    docs = client.get(
        f"{API}/knowledge-base/{kb['id']}/documents", headers=alice
    ).json()["data"]["items"]
    assert docs == []
    assert not list(Path(settings.rag_upload_dir).rglob("*.md"))


def test_other_user_cannot_touch_document(rag_client):
    client, _mock, settings = rag_client
    alice = _login_new(client, "alice")
    bob = _login_new(client, "bob")
    kb = create_kb(client, alice)
    uploaded = upload_document(client, alice, kb["id"], content=FAQ_MD)
    assert uploaded.status_code == 200, uploaded.text
    doc_id = uploaded.json()["data"]["id"]

    assert (
        upload_document(client, bob, kb["id"], content=FAQ_MD).status_code == 404
    )
    assert (
        client.get(
            f"{API}/knowledge-base/{kb['id']}/documents/{doc_id}", headers=bob
        ).status_code
        == 404
    )
    assert (
        client.get(
            f"{API}/knowledge-base/{kb['id']}/documents/{doc_id}/chunks",
            headers=bob,
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"{API}/knowledge-base/{kb['id']}/documents/{doc_id}", headers=bob
        ).status_code
        == 404
    )

    assert (
        client.delete(
            f"{API}/knowledge-base/{kb['id']}/documents/{doc_id}", headers=alice
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"{API}/knowledge-base/{kb['id']}/documents/{doc_id}", headers=alice
        ).status_code
        == 404
    )
    assert not list(Path(settings.rag_upload_dir).rglob("*.md"))
