from __future__ import annotations

import json
import logging

import httpx
import pytest

from blissagent.ai.config import load_ai_settings
from blissagent.ai.errors import AIConfigError, ModelCallFailed, ModelQuotaExceeded
from blissagent.ai.schema import ChatMessage, ChatRequest
from blissagent.common.logging import SecretRedactionFilter
from tests.ai_support import (
    PRINCIPAL,
    chat_body,
    make_settings,
    quota_config,
    run_with_services,
)


def _request() -> ChatRequest:
    return ChatRequest(messages=(ChatMessage(role="user", content="hi"),))


def test_config_rejects_plaintext_api_key(tmp_path):
    config = tmp_path / "ai.toml"
    config.write_text(
        '[providers.p1]\n'
        'base_url = "https://api.example.com/v1"\n'
        'api_key = "sk-SECRET-DO-NOT-ECHO"\n'
        'api_key_env = "P1_KEY"\n',
        encoding="utf-8",
    )
    with pytest.raises(AIConfigError) as excinfo:
        load_ai_settings(str(config), env={})
    assert "AI 配置文件不允许写入 api_key" in str(excinfo.value)
    assert "sk-SECRET-DO-NOT-ECHO" not in str(excinfo.value)


def test_admin_view_never_contains_secrets():
    settings = make_settings()
    view = settings.admin_view()
    rendered = json.dumps(view, ensure_ascii=False)
    assert "key-1" not in rendered
    assert "key-2" not in rendered
    assert "api_key" not in view["providers"]["p1"]
    assert view["providers"]["p1"]["api_key_present"] is True
    assert settings.secret_values() == ["key-1", "key-2"]


def test_upstream_error_body_not_leaked_in_model_error():
    settings = make_settings()

    def handler(request):
        return httpx.Response(
            500,
            request=request,
            json={"error": {"message": "sk-LEAK-SECRET-123456"}},
        )

    with pytest.raises(ModelCallFailed) as excinfo:
        run_with_services(
            settings,
            handler,
            lambda services: services.llm.chat(_request(), principal=PRINCIPAL),
        )
    assert str(excinfo.value) == "大模型调用失败，请稍后再试"
    assert "LEAK" not in str(excinfo.value)
    cause = excinfo.value.__cause__
    assert "LEAK" not in str(cause)


def test_quota_blocks_requests_before_upstream():
    settings = make_settings(quota=quota_config(user_requests_per_minute=1))
    calls: list[httpx.Request] = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, request=request, json=chat_body("ok"))

    async def operation(services):
        await services.llm.chat(_request(), principal=PRINCIPAL)
        with pytest.raises(ModelQuotaExceeded):
            await services.llm.chat(_request(), principal=PRINCIPAL)

    run_with_services(settings, handler, operation)
    assert len(calls) == 1


def test_secret_redaction_filter_masks_model_keys():
    record = logging.LogRecord(
        "blissagent.test",
        logging.ERROR,
        __file__,
        1,
        "provider failed with key %s",
        ("sk-PLAINTEXT-123456789",),
        None,
    )
    SecretRedactionFilter(["sk-PLAINTEXT-123456789"]).filter(record)
    message = record.getMessage()
    assert "sk-PLAINTEXT-123456789" not in message
    assert "***" in message
