from __future__ import annotations

import pytest

from tests.conftest import ADMIN_PASSWORD, API

NEW_PASSWORD = "New-pass-456"  # gitleaks:allow


def test_health_is_public(client):
    response = client.get(f"{API}/health")
    assert response.status_code == 200
    body = response.json()
    assert body["code"] == "0"
    assert body["data"] == {"status": "ok", "version": "0.1.0"}
    assert response.headers["x-request-id"]


def test_request_id_echoes_valid_value_only(client):
    response = client.get(f"{API}/health", headers={"X-Request-Id": "req-12345678"})
    assert response.headers["x-request-id"] == "req-12345678"
    bad = client.get(f"{API}/health", headers={"X-Request-Id": "bad id!"})
    assert bad.headers["x-request-id"] != "bad id!"


def test_me_requires_token(client):
    response = client.get(f"{API}/user/me")
    assert response.status_code == 401
    assert response.json()["code"] == "A0401"


def test_login_and_me_with_bearer_and_raw_token(client, admin_user, login):
    token = login()
    for header in (f"Bearer {token}", token):
        response = client.get(f"{API}/user/me", headers={"Authorization": header})
        assert response.status_code == 200, response.text
        assert response.json()["data"]["username"] == "admin"


def test_wrong_password_and_lockout(client, admin_user):
    for _ in range(3):
        response = client.post(
            f"{API}/auth/login",
            json={"username": "admin", "password": "wrong-pass-123"},  # gitleaks:allow
        )
        assert response.status_code == 401
    locked = client.post(
        f"{API}/auth/login",
        json={"username": "admin", "password": ADMIN_PASSWORD},
    )
    assert locked.status_code == 429
    assert locked.json()["message"] == "登录尝试过于频繁，请稍后再试"


def test_logout_invalidates_token(client, admin_user, login):
    token = login()
    headers = {"Authorization": f"Bearer {token}"}
    assert client.post(f"{API}/auth/logout", headers=headers).status_code == 200
    assert client.get(f"{API}/user/me", headers=headers).status_code == 401


def test_change_password_invalidates_old_token_and_password(
    client, admin_user, login
):
    token = login()
    headers = {"Authorization": f"Bearer {token}"}
    response = client.put(
        f"{API}/user/password",
        headers=headers,
        json={
            "current_password": ADMIN_PASSWORD,
            "new_password": NEW_PASSWORD,
        },
    )
    assert response.status_code == 200, response.text
    assert client.get(f"{API}/user/me", headers=headers).status_code == 401
    assert (
        client.post(
            f"{API}/auth/login",
            json={"username": "admin", "password": ADMIN_PASSWORD},
        ).status_code
        == 401
    )
    assert login(password=NEW_PASSWORD)


def test_login_validation_rejects_extra_fields(client, admin_user):
    response = client.post(
        f"{API}/auth/login",
        json={
            "username": "admin",
            "password": ADMIN_PASSWORD,
            "role": "admin",
        },
    )
    assert response.status_code == 422
    assert response.json()["code"] == "A0422"


def test_failed_login_is_audited(client, admin_user, app):
    from sqlalchemy import select

    from blissagent.system.entity import AuditLog

    client.post(
        f"{API}/auth/login",
        json={"username": "admin", "password": "wrong-pass-123"},  # gitleaks:allow
    )
    with app.state.container.database.session() as db:
        rows = (
            db.execute(select(AuditLog).where(AuditLog.action == "auth.login"))
            .scalars()
            .all()
        )
    assert any(row.result == "failure" for row in rows)


def test_create_app_requires_jwt_secret(settings):
    from blissagent.application import create_app

    insecure = settings.model_copy(update={"jwt_secret": ""})
    with pytest.raises(RuntimeError):
        create_app(insecure)
