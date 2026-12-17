from __future__ import annotations

import json

import pytest

from blissagent.ai.config import load_ai_settings
from blissagent.ai.errors import AIConfigError

TEST_API_KEY = "sk-test-secret-0123456789"  # gitleaks:allow
LEAKED_API_KEY = "sk-leak-0123456789"  # gitleaks:allow

VALID_TOML = """\
[providers.p]
base_url = "https://api.example.test/v1"
api_key_env = "TEST_AI_KEY"

[chat]
default_tier = "standard"
deep_thinking_tier = "deep"

[[chat.candidates]]
id = "m-fast"
provider = "p"
model = "fast-model"

[[chat.candidates]]
id = "m-deep"
provider = "p"
model = "deep-model"
supports_thinking = true

[chat.tiers.fast]
candidates = ["m-fast"]
timeout_ms = 1000

[chat.tiers.standard]
candidates = ["m-fast", "m-deep"]
timeout_ms = 2000

[chat.tiers.deep]
candidates = ["m-deep"]
timeout_ms = 3000

[embedding]
default_model = ""

[rerank]
default_model = ""
"""


def _write(tmp_path, text: str) -> str:
    path = tmp_path / "ai.toml"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_load_valid_config_resolves_key_from_environment(tmp_path):
    settings = load_ai_settings(
        _write(tmp_path, VALID_TOML), env={"TEST_AI_KEY": TEST_API_KEY}
    )
    provider = settings.providers["p"]
    assert provider.api_key == TEST_API_KEY
    view = settings.admin_view()
    assert TEST_API_KEY not in json.dumps(view, ensure_ascii=False)
    assert view["providers"]["p"]["api_key_present"] is True
    assert "api_key" not in view["providers"]["p"]
    assert [candidate.id for candidate in settings.chat.candidates] == [
        "m-fast",
        "m-deep",
    ]
    assert set(settings.chat.tiers) == {"fast", "standard", "deep"}


def test_missing_environment_key_keeps_provider_unconfigured(tmp_path):
    settings = load_ai_settings(_write(tmp_path, VALID_TOML), env={})
    assert settings.providers["p"].api_key == ""
    assert settings.admin_view()["providers"]["p"]["api_key_present"] is False


def test_empty_config_file_disables_ai_layer():
    settings = load_ai_settings("")
    assert settings.providers == {}
    assert settings.chat.candidates == []
    assert settings.embedding.candidates == []
    assert settings.rerank.candidates == []


def test_missing_and_malformed_config_file(tmp_path):
    with pytest.raises(AIConfigError, match="AI 配置文件不存在"):
        load_ai_settings(str(tmp_path / "missing.toml"))
    bad = tmp_path / "bad.toml"
    bad.write_text("providers = [", encoding="utf-8")
    with pytest.raises(AIConfigError, match="AI 配置文件格式错误"):
        load_ai_settings(str(bad))


def test_config_rejects_plaintext_api_key(tmp_path):
    text = VALID_TOML.replace(
        'api_key_env = "TEST_AI_KEY"', f'api_key = "{LEAKED_API_KEY}"'
    )
    with pytest.raises(AIConfigError) as excinfo:
        load_ai_settings(_write(tmp_path, text), env={})
    assert "不允许写入 api_key" in str(excinfo.value)
    assert LEAKED_API_KEY not in str(excinfo.value)


def test_tiers_must_contain_all_three_names(tmp_path):
    text = VALID_TOML.replace(
        '[chat.tiers.deep]\ncandidates = ["m-deep"]\ntimeout_ms = 3000\n', ""
    )
    with pytest.raises(AIConfigError) as excinfo:
        load_ai_settings(_write(tmp_path, text), env={})
    assert "fast、standard、deep" in str(excinfo.value)


def test_deep_tier_requires_thinking_candidate(tmp_path):
    text = VALID_TOML.replace("supports_thinking = true", "supports_thinking = false")
    with pytest.raises(AIConfigError) as excinfo:
        load_ai_settings(_write(tmp_path, text), env={})
    assert "deep 档位至少需要一个启用且支持深度思考的候选模型" in str(
        excinfo.value
    )


def test_candidate_must_reference_known_provider(tmp_path):
    text = VALID_TOML.replace(
        'provider = "p"\nmodel = "fast-model"',
        'provider = "ghost"\nmodel = "fast-model"',
    )
    with pytest.raises(AIConfigError) as excinfo:
        load_ai_settings(_write(tmp_path, text), env={})
    assert "未配置的 provider: ghost" in str(excinfo.value)


def test_duplicate_candidate_id_rejected(tmp_path):
    text = VALID_TOML.replace('id = "m-deep"', 'id = "m-fast"')
    with pytest.raises(AIConfigError) as excinfo:
        load_ai_settings(_write(tmp_path, text), env={})
    assert "chat 候选 id 重复: m-fast" in str(excinfo.value)


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        (
            'base_url = "https://api.example.test/v1"',
            'base_url = "https://user:pass@api.example.test/v1"',
            "base_url 不允许包含凭据",
        ),
        (
            'api_key_env = "TEST_AI_KEY"',
            'api_key_env = "bad name"',
            "api_key_env 必须是合法的环境变量名",
        ),
        (
            'api_key_env = "TEST_AI_KEY"',
            'api_key_env = "TEST_AI_KEY"\nchat_path = "https://evil.test"',
            "接口路径必须是以 / 开头的相对路径",
        ),
        (
            'deep_thinking_tier = "deep"',
            'deep_thinking_tier = "deep"\nextra_key = 1',
            "AI 配置校验失败",
        ),
    ],
)
def test_invalid_config_values_are_rejected(tmp_path, old, new, message):
    text = VALID_TOML.replace(old, new, 1)
    with pytest.raises(AIConfigError) as excinfo:
        load_ai_settings(_write(tmp_path, text), env={})
    assert message in str(excinfo.value)


def test_retry_defaults_and_admin_view(tmp_path):
    settings = load_ai_settings(_write(tmp_path, VALID_TOML), env={})
    assert settings.retry.max_attempts_per_candidate == 2
    view = settings.admin_view()
    assert view["retry"]["max_attempts_per_candidate"] == 2
    assert view["retry"]["total_timeout_ms"] == 120_000


def test_retry_config_is_validated(tmp_path):
    bad = VALID_TOML + "\n[retry]\nmax_attempts_per_candidate = 0\n"
    with pytest.raises(AIConfigError, match="AI 配置校验失败"):
        load_ai_settings(_write(tmp_path, bad), env={})
    bad_delay = (
        VALID_TOML
        + "\n[retry]\nbase_delay_ms = 500\nmax_delay_ms = 100\n"
    )
    with pytest.raises(AIConfigError) as excinfo:
        load_ai_settings(_write(tmp_path, bad_delay), env={})
    assert "max_delay_ms 不能小于 retry.base_delay_ms" in str(excinfo.value)
