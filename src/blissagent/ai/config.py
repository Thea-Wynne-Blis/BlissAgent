"""AI 层配置：TOML 描述 Provider、候选、档位、熔断与配额，密钥只从环境变量解析。"""

from __future__ import annotations

import os
import re
import tomllib
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlparse

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)

from blissagent.ai.errors import AIConfigError

_PROJECT_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_AI_CONFIG_FILE = "config/ai.toml"
ALLOWED_TIER_NAMES = ("fast", "standard", "deep")

_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
_ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ProviderConfig(_StrictModel):
    """模型供应商接入点；api_key 只在运行时由 api_key_env 注入。"""

    base_url: str
    api_key_env: str = ""
    api_key: str = Field(default="", repr=False)
    chat_path: str = "/chat/completions"
    embedding_path: str = "/embeddings"
    rerank_path: str = ""

    @field_validator("base_url")
    @classmethod
    def _validate_base_url(cls, value: str) -> str:
        value = value.strip()
        parsed = urlparse(value)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            raise ValueError("base_url 必须是 http(s) 绝对地址")
        if parsed.username or parsed.password:
            raise ValueError("base_url 不允许包含凭据")
        if parsed.fragment:
            raise ValueError("base_url 不允许包含 fragment")
        return value.rstrip("/")

    @field_validator("api_key_env")
    @classmethod
    def _validate_api_key_env(cls, value: str) -> str:
        value = value.strip()
        if value and not _ENV_NAME_RE.fullmatch(value):
            raise ValueError("api_key_env 必须是合法的环境变量名")
        return value

    @field_validator("chat_path", "embedding_path", "rerank_path")
    @classmethod
    def _validate_path(cls, value: str) -> str:
        value = value.strip()
        if value:
            if (
                not value.startswith("/")
                or ".." in value
                or "://" in value
                or any(char.isspace() for char in value)
            ):
                raise ValueError("接口路径必须是以 / 开头的相对路径")
        return value

    def is_configured(self) -> bool:
        """是否具备调用凭据；未声明 api_key_env 视为无需鉴权（如本地 Ollama）。"""
        return bool(self.api_key) or not self.api_key_env


class ModelCandidate(_StrictModel):
    id: str
    provider: str
    model: str
    dimension: int | None = Field(default=None, ge=1, le=16_384)
    priority: int = Field(default=100, ge=0, le=10_000)
    enabled: bool = True
    supports_thinking: bool = False

    @field_validator("id", "provider")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        if not _NAME_RE.fullmatch(value):
            raise ValueError("标识只能包含字母、数字、下划线、点和短横线（1-64 个字符）")
        return value

    @field_validator("model")
    @classmethod
    def _validate_model(cls, value: str) -> str:
        value = value.strip()
        if not value or len(value) > 128:
            raise ValueError("model 不能为空且不超过 128 个字符")
        return value


class TierConfig(_StrictModel):
    candidates: list[str] = Field(min_length=1)
    timeout_ms: int = Field(ge=1, le=600_000)


class ChatConfig(_StrictModel):
    candidates: list[ModelCandidate] = Field(default_factory=list)
    tiers: dict[str, TierConfig] = Field(default_factory=dict)
    default_tier: str = "standard"
    deep_thinking_tier: str = "deep"


class EmbeddingConfig(_StrictModel):
    default_model: str = ""
    candidates: list[ModelCandidate] = Field(default_factory=list)
    timeout_ms: int = Field(default=60_000, ge=1, le=600_000)
    max_batch_size: int = Field(default=64, ge=1, le=2048)


class RerankConfig(_StrictModel):
    default_model: str = ""
    candidates: list[ModelCandidate] = Field(default_factory=list)
    timeout_ms: int = Field(default=60_000, ge=1, le=600_000)


class SelectionConfig(_StrictModel):
    failure_threshold: int = Field(default=2, ge=1, le=20)
    open_duration_ms: int = Field(default=30_000, ge=100, le=3_600_000)


class QuotaConfig(_StrictModel):
    enabled: bool = True
    user_requests_per_minute: int = Field(default=30, ge=1, le=100_000)
    tenant_requests_per_minute: int = Field(default=300, ge=1, le=100_000)
    user_tokens_per_day: int = Field(default=1_000_000, ge=1, le=10_000_000_000)
    tenant_tokens_per_day: int = Field(default=10_000_000, ge=1, le=100_000_000_000)


class RetryConfig(_StrictModel):
    """模型调用的重试策略：单候选尝试次数、退避与单次顶层调用总时限。"""

    max_attempts_per_candidate: int = Field(default=2, ge=1, le=10)
    base_delay_ms: int = Field(default=250, ge=0, le=60_000)
    max_delay_ms: int = Field(default=2000, ge=0, le=300_000)
    total_timeout_ms: int = Field(default=120_000, ge=0, le=3_600_000)

    @model_validator(mode="after")
    def _validate_delays(self) -> "RetryConfig":
        if self.max_delay_ms < self.base_delay_ms:
            raise ValueError("retry.max_delay_ms 不能小于 retry.base_delay_ms")
        return self


class AISettings(_StrictModel):
    providers: dict[str, ProviderConfig] = Field(default_factory=dict)
    chat: ChatConfig = Field(default_factory=ChatConfig)
    embedding: EmbeddingConfig = Field(default_factory=EmbeddingConfig)
    rerank: RerankConfig = Field(default_factory=RerankConfig)
    selection: SelectionConfig = Field(default_factory=SelectionConfig)
    quota: QuotaConfig = Field(default_factory=QuotaConfig)
    retry: RetryConfig = Field(default_factory=RetryConfig)

    @model_validator(mode="after")
    def _validate_consistency(self) -> "AISettings":
        for name in self.providers:
            if not _NAME_RE.fullmatch(name):
                raise ValueError(f"provider 名称不合法: {name}")
        self._validate_chat()
        self._validate_embedding()
        self._validate_rerank()
        return self

    def _validate_group_candidates(
        self, candidates: list[ModelCandidate], group: str
    ) -> dict[str, ModelCandidate]:
        by_id: dict[str, ModelCandidate] = {}
        for candidate in candidates:
            if candidate.id in by_id:
                raise ValueError(f"{group} 候选 id 重复: {candidate.id}")
            if candidate.provider not in self.providers:
                raise ValueError(
                    f"{group} 候选 {candidate.id} 引用了未配置的 provider: "
                    f"{candidate.provider}"
                )
            by_id[candidate.id] = candidate
        return by_id

    def _validate_chat(self) -> None:
        chat = self.chat
        by_id = self._validate_group_candidates(chat.candidates, "chat")
        if not chat.candidates and not chat.tiers:
            return
        if not chat.candidates:
            raise ValueError("chat.candidates 不能为空")
        if set(chat.tiers) != set(ALLOWED_TIER_NAMES):
            raise ValueError(
                "chat.tiers 必须且只能包含 fast、standard、deep 三个档位"
            )
        if chat.default_tier not in chat.tiers:
            raise ValueError("chat.default_tier 必须指向已配置档位")
        if chat.deep_thinking_tier not in chat.tiers:
            raise ValueError("chat.deep_thinking_tier 必须指向已配置档位")
        for candidate in by_id.values():
            if not self.providers[candidate.provider].chat_path:
                raise ValueError(f"Provider {candidate.provider} 缺少 chat_path")
        for tier_name, tier in chat.tiers.items():
            unknown = [cid for cid in tier.candidates if cid not in by_id]
            if unknown:
                raise ValueError(
                    f"chat.tiers.{tier_name} 引用了未登记的候选: "
                    f"{', '.join(unknown)}"
                )
        deep = chat.tiers[chat.deep_thinking_tier]
        if not any(
            by_id[cid].enabled and by_id[cid].supports_thinking
            for cid in deep.candidates
        ):
            raise ValueError("deep 档位至少需要一个启用且支持深度思考的候选模型")

    def _validate_embedding(self) -> None:
        cfg = self.embedding
        by_id = self._validate_group_candidates(cfg.candidates, "embedding")
        if not cfg.candidates:
            if cfg.default_model:
                raise ValueError("embedding.default_model 指向不存在的候选")
            return
        if not cfg.default_model:
            raise ValueError("embedding.default_model 未配置")
        if cfg.default_model not in by_id:
            raise ValueError("embedding.default_model 指向不存在的候选")
        for candidate in cfg.candidates:
            if not self.providers[candidate.provider].embedding_path:
                raise ValueError(
                    f"Provider {candidate.provider} 缺少 embedding_path"
                )

    def _validate_rerank(self) -> None:
        cfg = self.rerank
        by_id = self._validate_group_candidates(cfg.candidates, "rerank")
        if not cfg.candidates:
            if cfg.default_model:
                raise ValueError("rerank.default_model 指向不存在的候选")
            return
        if not cfg.default_model:
            raise ValueError("rerank.default_model 未配置")
        if cfg.default_model not in by_id:
            raise ValueError("rerank.default_model 指向不存在的候选")
        for candidate in cfg.candidates:
            if not self.providers[candidate.provider].rerank_path:
                raise ValueError(f"Provider {candidate.provider} 缺少 rerank_path")

    def secret_values(self) -> list[str]:
        return [
            provider.api_key
            for provider in self.providers.values()
            if provider.api_key
        ]

    def admin_view(self) -> dict:
        """管理端只读视图：不返回任何密钥，只返回是否已配置。"""
        return {
            "providers": {
                name: {
                    "base_url": provider.base_url,
                    "api_key_env": provider.api_key_env,
                    "api_key_present": bool(provider.api_key),
                    "chat_path": provider.chat_path,
                    "embedding_path": provider.embedding_path,
                    "rerank_path": provider.rerank_path,
                }
                for name, provider in self.providers.items()
            },
            "chat": {
                "default_tier": self.chat.default_tier,
                "deep_thinking_tier": self.chat.deep_thinking_tier,
                "candidates": [
                    candidate.model_dump() for candidate in self.chat.candidates
                ],
                "tiers": {
                    name: tier.model_dump()
                    for name, tier in self.chat.tiers.items()
                },
            },
            "embedding": self.embedding.model_dump(),
            "rerank": self.rerank.model_dump(),
            "selection": self.selection.model_dump(),
            "quota": self.quota.model_dump(),
            "retry": self.retry.model_dump(),
        }


def load_ai_settings(
    config_file: str, *, env: Mapping[str, str] | None = None
) -> AISettings:
    """加载 AI 配置；空值表示禁用 AI 层；显式路径不存在时报错。"""
    path_value = (config_file or "").strip()
    if not path_value:
        return AISettings()
    path = Path(path_value)
    if not path.is_absolute():
        path = _PROJECT_ROOT / path
    if not path.is_file():
        raise AIConfigError(f"AI 配置文件不存在: {path_value}")
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise AIConfigError(f"AI 配置文件格式错误: {path_value}") from exc
    if not isinstance(raw, dict):
        raise AIConfigError("AI 配置文件顶层必须是表")
    providers = raw.get("providers")
    if isinstance(providers, dict):
        for name, provider in providers.items():
            if isinstance(provider, dict) and "api_key" in provider:
                raise AIConfigError(
                    f"AI 配置文件不允许写入 api_key（provider={name}），"
                    "请使用 api_key_env"
                )
    try:
        settings = AISettings.model_validate(raw)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(part) for part in error['loc']) or 'config'}: "
            f"{error['msg']}"
            for error in exc.errors()[:5]
        )
        raise AIConfigError(f"AI 配置校验失败: {details}") from exc
    environment = os.environ if env is None else env
    resolved_providers = {
        name: provider.model_copy(
            update={
                "api_key": (
                    environment.get(provider.api_key_env, "")
                    if provider.api_key_env
                    else ""
                )
            }
        )
        for name, provider in settings.providers.items()
    }
    return settings.model_copy(update={"providers": resolved_providers})
