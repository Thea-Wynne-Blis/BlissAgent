from __future__ import annotations

import os
from pathlib import Path

import pytest
from dotenv import dotenv_values
from fastapi.testclient import TestClient

from blissagent.application import create_app
from blissagent.common.db import Base, build_engine
from blissagent.config import Settings
from blissagent.rag import entity as _rag_models  # noqa: F401  建表前注册模型
from blissagent.system import entity as _system_models  # noqa: F401  建表前注册模型
from blissagent.system.composition import build_user_service
from tests.rag_support import rag_ai, rag_client  # noqa: F401  注册 RAG 测试 fixtures

ROOT = Path(__file__).resolve().parents[1]
API = "/api/ragent"
ADMIN_PASSWORD = "Admin-pass-123"  # gitleaks:allow


def _test_database_url() -> str:
    url = os.environ.get("BLISSAGENT_TEST_DATABASE_URL", "")
    if not url:
        url = (dotenv_values(ROOT / ".env") or {}).get("BLISSAGENT_TEST_DATABASE_URL", "") or ""
    if not url:
        raise RuntimeError(
            "需要 BLISSAGENT_TEST_DATABASE_URL（PostgreSQL 测试库）；可在 .env 中配置"
        )
    return url


@pytest.fixture(scope="session")
def test_db_url() -> str:
    return _test_database_url()


@pytest.fixture()
def clean_database(test_db_url):
    """每个用例使用干净的 PostgreSQL 测试库（逐表重建，不触碰开发库）。"""
    engine = build_engine(test_db_url)
    Base.metadata.drop_all(engine, checkfirst=True)
    Base.metadata.create_all(engine)
    try:
        yield
    finally:
        Base.metadata.drop_all(engine, checkfirst=True)
        engine.dispose()


@pytest.fixture()
def settings(test_db_url, clean_database, tmp_path):
    return Settings(
        _env_file=None,
        environment="test",
        database_url=test_db_url,
        jwt_secret="test-secret-value-that-is-longer-than-32-chars",
        bcrypt_rounds=4,
        login_max_failures=3,
        login_lockout_minutes=5,
        bootstrap_admin_username="",
        bootstrap_admin_password="",
        docs_enabled=False,
        rag_upload_dir=str(tmp_path / "uploads"),
    )


@pytest.fixture()
def app(settings):
    return create_app(settings)


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def make_user(client):
    container = client.app.state.container

    def _make(
        username: str,
        password: str,
        *,
        role: str = "user",
        tenant: str = "default",
    ):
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

    return _make


@pytest.fixture()
def admin_user(make_user):
    return make_user("admin", ADMIN_PASSWORD, role="admin")


@pytest.fixture()
def login(client):
    def _login(
        username: str = "admin",
        password: str = ADMIN_PASSWORD,
        tenant: str = "default",
    ) -> str:
        response = client.post(
            f"{API}/auth/login",
            json={"username": username, "password": password, "tenant_id": tenant},
        )
        assert response.status_code == 200, response.text
        return response.json()["data"]["access_token"]

    return _login
