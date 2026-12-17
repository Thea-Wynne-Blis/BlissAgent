from __future__ import annotations

import pytest

from blissagent.ai.config import (
    AISettings,
    ChatConfig,
    EmbeddingConfig,
    ModelCandidate,
    ProviderConfig,
    QuotaConfig,
    RerankConfig,
    TierConfig,
)
from blissagent.ai.errors import AIConfigError, ModelQuotaExceeded
from blissagent.ai.health import CircuitState, ModelHealthStore
from blissagent.ai.quota import QuotaManager
from blissagent.ai.schema import ChatMessage, Principal
from blissagent.ai.selector import ModelSelector
from blissagent.ai.tokens import estimate_messages_tokens, estimate_text_tokens
from tests.ai_support import default_providers, make_settings, quota_config


def test_health_opens_trips_and_recovers_via_single_probe():
    now = [100.0]
    store = ModelHealthStore(
        failure_threshold=2,
        open_duration_ms=1000,
        clock=lambda: now[0],
    )
    key = "chat:c1"
    assert store.allow(key)
    store.record_failure(key)
    assert store.state(key) is CircuitState.CLOSED
    store.record_failure(key)
    assert store.state(key) is CircuitState.OPEN
    assert store.allow(key) is False
    now[0] += 1.0
    assert store.allow(key) is True
    assert store.state(key) is CircuitState.HALF_OPEN
    assert store.allow(key) is False
    store.record_success(key)
    assert store.state(key) is CircuitState.CLOSED
    assert store.allow(key) is True


def test_health_half_open_failure_reopens_and_release_probe():
    now = [0.0]
    store = ModelHealthStore(
        failure_threshold=1,
        open_duration_ms=1000,
        clock=lambda: now[0],
    )
    store.allow("k")
    store.record_failure("k")
    now[0] += 2.0
    assert store.allow("k") is True
    store.release_probe("k")
    assert store.state("k") is CircuitState.HALF_OPEN
    assert store.allow("k") is True
    store.record_failure("k")
    assert store.state("k") is CircuitState.OPEN
    assert store.allow("k") is False


def test_quota_rpm_per_user_and_tenant_windows():
    now = [1_700_000_000.0]
    config = quota_config(user_requests_per_minute=2, tenant_requests_per_minute=10)
    quota = QuotaManager(config, clock=lambda: now[0])
    user1 = Principal(user_id="u1", tenant_id="t1")
    user2 = Principal(user_id="u2", tenant_id="t1")
    quota.check(user1)
    quota.check(user1)
    with pytest.raises(ModelQuotaExceeded) as excinfo:
        quota.check(user1)
    assert excinfo.value.status_code == 429
    quota.check(user2)
    now[0] += 61.0
    quota.check(user1)


def test_quota_tenant_rpm_shared_across_users():
    now = [1_700_000_000.0]
    config = quota_config(user_requests_per_minute=10, tenant_requests_per_minute=2)
    quota = QuotaManager(config, clock=lambda: now[0])
    quota.check(Principal(user_id="u1", tenant_id="t1"))
    quota.check(Principal(user_id="u2", tenant_id="t1"))
    with pytest.raises(ModelQuotaExceeded):
        quota.check(Principal(user_id="u3", tenant_id="t1"))
    quota.check(Principal(user_id="u1", tenant_id="t2"))


def test_quota_daily_token_budget_per_user_and_tenant():
    now = [1_700_000_000.0]
    config = quota_config(
        user_requests_per_minute=10,
        tenant_requests_per_minute=10,
        user_tokens_per_day=10,
        tenant_tokens_per_day=15,
    )
    quota = QuotaManager(config, clock=lambda: now[0])
    user1 = Principal(user_id="u1", tenant_id="t1")
    user2 = Principal(user_id="u2", tenant_id="t1")
    quota.record_usage(user1, 10)
    with pytest.raises(ModelQuotaExceeded) as excinfo:
        quota.check(user1)
    assert "Token 预算已用尽" in excinfo.value.message
    quota.check(user2)
    quota.record_usage(user2, 5)
    with pytest.raises(ModelQuotaExceeded) as excinfo:
        quota.check(Principal(user_id="u3", tenant_id="t1"))
    assert "Token 预算已用尽" in excinfo.value.message


def test_quota_disabled_allows_everything():
    quota = QuotaManager(
        QuotaConfig(
            enabled=False,
            user_requests_per_minute=1,
            tenant_requests_per_minute=1,
            user_tokens_per_day=1,
            tenant_tokens_per_day=1,
        )
    )
    for _ in range(3):
        quota.check(Principal(user_id="u1", tenant_id="t1"))
    quota.record_usage(Principal(user_id="u1", tenant_id="t1"), 10_000)


def test_chat_targets_resolve_tiers_and_preferred():
    selector = ModelSelector(make_settings())
    assert [t.candidate.id for t in selector.chat_targets()] == ["c1", "c2"]
    assert [t.candidate.id for t in selector.chat_targets(tier="fast")] == ["c1"]
    assert [t.candidate.id for t in selector.chat_targets(thinking=True)] == ["c2"]
    assert [t.candidate.id for t in selector.chat_targets(preferred_model_id="c2")] == [
        "c2",
        "c1",
    ]
    assert [
        t.candidate.id
        for t in selector.chat_targets(thinking=True, preferred_model_id="c1")
    ] == ["c2"]
    assert selector.chat_targets()[0].timeout_ms == 5000
    with pytest.raises(AIConfigError, match="未配置的模型档位: turbo"):
        selector.chat_targets(tier="turbo")  # type: ignore[arg-type]


def test_disabled_candidate_filtered_and_empty_chat_returns_empty():
    chat = ChatConfig(
        candidates=[
            ModelCandidate(id="c1", provider="p1", model="m1", enabled=False),
            ModelCandidate(
                id="c2", provider="p2", model="m2", supports_thinking=True
            ),
        ],
        tiers={
            "fast": TierConfig(candidates=["c1"], timeout_ms=1000),
            "standard": TierConfig(candidates=["c1", "c2"], timeout_ms=1000),
            "deep": TierConfig(candidates=["c2"], timeout_ms=1000),
        },
    )
    selector = ModelSelector(make_settings(chat=chat))
    assert [t.candidate.id for t in selector.chat_targets()] == ["c2"]
    assert ModelSelector(AISettings()).chat_targets() == []


def test_embedding_and_rerank_targets_ordering():
    embedding = EmbeddingConfig(
        default_model="e1",
        candidates=[
            ModelCandidate(id="e1", provider="p1", model="embed-1", priority=200),
            ModelCandidate(id="e2", provider="p2", model="embed-2", priority=100),
        ],
    )
    rerank = RerankConfig(
        default_model="r1",
        candidates=[
            ModelCandidate(id="r1", provider="p1", model="rr-1", priority=100),
            ModelCandidate(id="r2", provider="p2", model="rr-2", priority=50),
        ],
    )
    selector = ModelSelector(make_settings(embedding=embedding, rerank=rerank))
    assert [t.candidate.id for t in selector.embedding_targets()] == ["e1", "e2"]
    assert [
        t.candidate.id
        for t in selector.embedding_targets(preferred_model_id="e2")
    ] == ["e2", "e1"]
    assert [t.candidate.id for t in selector.rerank_targets()] == ["r1", "r2"]
    with pytest.raises(AIConfigError, match="Embedding 模型不可用: ghost"):
        selector.embedding_targets(preferred_model_id="ghost")
    with pytest.raises(AIConfigError, match="Rerank 模型不可用: ghost"):
        selector.rerank_targets(preferred_model_id="ghost")
    assert ModelSelector(AISettings()).embedding_targets() == []
    assert ModelSelector(AISettings()).rerank_targets() == []


def test_token_estimator_is_stable():
    assert estimate_text_tokens("") == 0
    assert estimate_text_tokens("abcd") == 1
    assert estimate_text_tokens("你好") == 2
    assert estimate_messages_tokens([ChatMessage(role="user", content="hi")]) >= 5


def test_unconfigured_provider_candidates_are_filtered():
    providers = default_providers()
    providers["p1"] = ProviderConfig(
        base_url="https://p1.test/v1", api_key_env="MISSING_P1_KEY"
    )
    embedding = EmbeddingConfig(
        default_model="e1",
        candidates=[
            ModelCandidate(id="e1", provider="p1", model="embed-1"),
            ModelCandidate(id="e2", provider="p2", model="embed-2"),
        ],
    )
    selector = ModelSelector(make_settings(providers=providers, embedding=embedding))
    assert [t.candidate.id for t in selector.chat_targets()] == ["c2"]
    assert [t.candidate.id for t in selector.embedding_targets()] == ["e2"]
    with pytest.raises(AIConfigError, match="Embedding 模型不可用: e1"):
        selector.embedding_targets(preferred_model_id="e1")
