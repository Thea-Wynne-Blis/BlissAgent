from __future__ import annotations

import pytest
from sqlalchemy import select, update

from tests.conftest import API

ALICE_PASSWORD = "Alice-pass-123"  # gitleaks:allow
NEW_ALICE_PASSWORD = "New-Alice-pass-456"  # gitleaks:allow
OTHER_PASSWORD = "Another-pass-123"  # gitleaks:allow
BOB_PASSWORD = "Bob-pass-123"  # gitleaks:allow
ADMIN2_PASSWORD = "Admin2-pass-123"  # gitleaks:allow
ROOT_PASSWORD = "Root-pass-123"  # gitleaks:allow


@pytest.fixture()
def auth_headers(admin_user, login):
    return {"Authorization": f"Bearer {login()}"}


def _create_user(client, headers, username="alice", password=ALICE_PASSWORD):
    response = client.post(
        f"{API}/users",
        headers=headers,
        json={"username": username, "password": password},
    )
    assert response.status_code == 200, response.text
    return response.json()["data"]


def test_admin_can_create_list_and_get_user(client, auth_headers):
    created = _create_user(client, auth_headers)
    listed = client.get(f"{API}/users", headers=auth_headers)
    assert listed.status_code == 200
    data = listed.json()["data"]
    assert data["total"] == 2
    assert {u["username"] for u in data["items"]} == {"admin", "alice"}
    fetched = client.get(f"{API}/users/{created['id']}", headers=auth_headers)
    assert fetched.status_code == 200
    assert fetched.json()["data"]["username"] == "alice"


def test_create_user_is_audited(client, auth_headers, app):
    from blissagent.system.entity import AuditLog

    created = _create_user(client, auth_headers)
    with app.state.container.database.session() as db:
        rows = (
            db.execute(select(AuditLog).where(AuditLog.action == "user.create"))
            .scalars()
            .all()
        )
    assert any(row.resource_id == created["id"] for row in rows)


def test_normal_user_cannot_access_user_admin(client, auth_headers):
    _create_user(client, auth_headers)
    token = client.post(
        f"{API}/auth/login",
        json={"username": "alice", "password": ALICE_PASSWORD},
    ).json()["data"]["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert client.get(f"{API}/users", headers=headers).status_code == 403
    assert (
        client.post(
            f"{API}/users",
            headers=headers,
            json={"username": "bob", "password": BOB_PASSWORD},
        ).status_code
        == 403
    )


def test_duplicate_username_conflicts(client, auth_headers):
    _create_user(client, auth_headers)
    response = client.post(
        f"{API}/users",
        headers=auth_headers,
        json={"username": "alice", "password": ALICE_PASSWORD},
    )
    assert response.status_code == 409
    assert response.json()["message"] == "用户名已存在"


def test_deactivate_user_blocks_login(client, auth_headers):
    created = _create_user(client, auth_headers)
    response = client.put(
        f"{API}/users/{created['id']}",
        headers=auth_headers,
        json={"is_active": False},
    )
    assert response.status_code == 200
    assert (
        client.post(
            f"{API}/auth/login",
            json={"username": "alice", "password": ALICE_PASSWORD},
        ).status_code
        == 401
    )


def test_reset_password_revokes_sessions(client, auth_headers, login):
    created = _create_user(client, auth_headers)
    alice = login(username="alice", password=ALICE_PASSWORD)
    response = client.put(
        f"{API}/users/{created['id']}",
        headers=auth_headers,
        json={"password": NEW_ALICE_PASSWORD},
    )
    assert response.status_code == 200
    assert (
        client.get(
            f"{API}/user/me", headers={"Authorization": f"Bearer {alice}"}
        ).status_code
        == 401
    )
    assert (
        client.post(
            f"{API}/auth/login",
            json={"username": "alice", "password": ALICE_PASSWORD},
        ).status_code
        == 401
    )
    assert login(username="alice", password=NEW_ALICE_PASSWORD)


def test_admin_cannot_change_own_password_via_user_update(
    client, auth_headers, admin_user
):
    response = client.put(
        f"{API}/users/{admin_user.id}",
        headers=auth_headers,
        json={"password": OTHER_PASSWORD},
    )
    assert response.status_code == 400
    assert response.json()["message"] == "请使用修改口令接口"


def test_admin_cannot_deactivate_or_delete_self(client, auth_headers, admin_user):
    assert (
        client.put(
            f"{API}/users/{admin_user.id}",
            headers=auth_headers,
            json={"is_active": False},
        ).status_code
        == 400
    )
    assert (
        client.delete(f"{API}/users/{admin_user.id}", headers=auth_headers).status_code
        == 400
    )


def test_delete_user_soft_deletes_and_404s(client, auth_headers):
    created = _create_user(client, auth_headers)
    assert (
        client.delete(
            f"{API}/users/{created['id']}", headers=auth_headers
        ).status_code
        == 200
    )
    assert (
        client.get(f"{API}/users/{created['id']}", headers=auth_headers).status_code
        == 404
    )
    assert (
        client.post(
            f"{API}/auth/login",
            json={"username": "alice", "password": ALICE_PASSWORD},
        ).status_code
        == 401
    )


def test_last_admin_is_protected_at_service_layer(
    client, admin_user, app, make_user
):
    from blissagent.common.errors import AppError
    from blissagent.system.entity import User
    from blissagent.system.composition import build_user_service

    container = app.state.container
    second = make_user("admin2", ADMIN2_PASSWORD, role="admin")
    with container.database.session() as db:
        db.execute(
            update(User).where(User.id == admin_user.id).values(is_active=False)
        )
        db.commit()
        service = build_user_service(container, db)
        with pytest.raises(AppError) as excinfo:
            service.update_user(
                admin=admin_user, user_id=second.id, is_active=False
            )
        assert excinfo.value.message == "至少保留一名可用的管理员"


def test_tenant_isolation(client, auth_headers, admin_user, login, make_user):

    make_user("root", ROOT_PASSWORD, tenant="other", role="admin")
    other_token = login(username="root", password=ROOT_PASSWORD, tenant="other")
    other_headers = {"Authorization": f"Bearer {other_token}"}
    response = client.get(f"{API}/users", headers=other_headers)
    assert response.status_code == 200
    assert {u["username"] for u in response.json()["data"]["items"]} == {"root"}
    assert (
        client.get(
            f"{API}/users/{admin_user.id}", headers=other_headers
        ).status_code
        == 404
    )
