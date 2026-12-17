from __future__ import annotations

import asyncio
from types import SimpleNamespace

import httpx

from blissagent.ai.runtime import build_ai_services
from blissagent.application import create_app
from blissagent.config import Settings
from blissagent.container import build_container
from blissagent.system.api.deps import require_admin
from tests.ai_support import make_settings

API = "/api/ragent"


def _settings() -> Settings:
    return Settings(
        _env_file=None,
        environment="test",
        database_url=(
            "postgresql+psycopg://blissagent:blissagent@localhost:5432/blissagent"
        ),
        jwt_secret="test-secret-value-that-is-longer-than-32-chars",
        bcrypt_rounds=4,
        docs_enabled=False,
        ai_config_file="",
    )


def _get(app, path: str):
    async def scenario():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            return await client.get(path)

    return asyncio.run(scenario())


def test_ai_config_disabled():
    app = create_app(_settings())
    app.state.container = SimpleNamespace(ai=None)
    app.dependency_overrides[require_admin] = lambda: object()
    response = _get(app, f"{API}/admin/ai/config")
    assert response.status_code == 200
    body = response.json()
    assert body["code"] == "0"
    assert body["data"] == {"enabled": False, "config": None}


def test_ai_config_enabled_masks_secrets():
    services = build_ai_services(make_settings())
    app = create_app(_settings(), ai=services)
    app.state.container = SimpleNamespace(ai=services)
    app.dependency_overrides[require_admin] = lambda: object()
    response = _get(app, f"{API}/admin/ai/config")
    assert response.status_code == 200
    body = response.json()
    assert body["code"] == "0"
    data = body["data"]
    assert data["enabled"] is True
    config = data["config"]
    assert config["providers"]["p1"]["api_key_present"] is True
    assert "api_key" not in config["providers"]["p1"]
    assert "key-1" not in response.text
    assert "key-2" not in response.text


def test_ai_config_requires_authentication():
    settings = _settings()
    app = create_app(settings)
    app.state.container = build_container(settings)
    response = _get(app, f"{API}/admin/ai/config")
    assert response.status_code == 401
    body = response.json()
    assert body["code"] == "A0401"
