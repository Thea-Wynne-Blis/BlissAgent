"""模型路由：档位解析、候选排序与目标描述。"""

from __future__ import annotations

from dataclasses import dataclass

from blissagent.ai.config import (
    ALLOWED_TIER_NAMES,
    AISettings,
    ModelCandidate,
    ProviderConfig,
)
from blissagent.ai.errors import AIConfigError
from blissagent.ai.schema import TierName


@dataclass(frozen=True, slots=True)
class RouteTarget:
    candidate: ModelCandidate
    provider_name: str
    provider: ProviderConfig
    timeout_ms: int


class ModelSelector:
    """纯函数式选择器：不处理熔断与配额，只给出有序候选目标。"""

    def __init__(self, settings: AISettings) -> None:
        self._settings = settings

    def chat_targets(
        self,
        *,
        tier: TierName | None = None,
        thinking: bool = False,
        preferred_model_id: str | None = None,
    ) -> list[RouteTarget]:
        chat = self._settings.chat
        if not chat.candidates and not chat.tiers:  # 未启用 AI 层：交给服务层抛统一 503
            return []
        tier_name = self._resolve_tier_name(tier, thinking)
        tier_config = chat.tiers.get(tier_name)
        if tier_config is None:
            raise AIConfigError(f"未配置的模型档位: {tier_name}")
        by_id = {candidate.id: candidate for candidate in chat.candidates}
        ordered: list[str] = []
        if preferred_model_id and preferred_model_id in tier_config.candidates:  # 显式指定优先，但只能在该档位内
            ordered.append(preferred_model_id)
        for candidate_id in tier_config.candidates:
            if candidate_id not in ordered:
                ordered.append(candidate_id)
        targets: list[RouteTarget] = []
        for candidate_id in ordered:
            candidate = by_id.get(candidate_id)
            if candidate is None or not candidate.enabled:
                continue
            if thinking and not candidate.supports_thinking:  # 思考档只挑声明支持的候选
                continue
            provider = self._settings.providers.get(candidate.provider)
            if provider is None or not provider.is_configured():
                continue
            targets.append(
                RouteTarget(
                    candidate=candidate,
                    provider_name=candidate.provider,
                    provider=provider,
                    timeout_ms=tier_config.timeout_ms,
                )
            )
        return targets

    def embedding_targets(
        self, preferred_model_id: str | None = None
    ) -> list[RouteTarget]:
        cfg = self._settings.embedding
        return self._priority_targets(
            candidates=cfg.candidates,
            default_model=cfg.default_model,
            preferred_model_id=preferred_model_id,
            timeout_ms=cfg.timeout_ms,
            explicit_error="Embedding 模型不可用",
        )

    def rerank_targets(
        self, preferred_model_id: str | None = None
    ) -> list[RouteTarget]:
        cfg = self._settings.rerank
        return self._priority_targets(
            candidates=cfg.candidates,
            default_model=cfg.default_model,
            preferred_model_id=preferred_model_id,
            timeout_ms=cfg.timeout_ms,
            explicit_error="Rerank 模型不可用",
        )

    def _priority_targets(
        self,
        *,
        candidates: list[ModelCandidate],
        default_model: str,
        preferred_model_id: str | None,
        timeout_ms: int,
        explicit_error: str,
    ) -> list[RouteTarget]:
        by_id = {candidate.id: candidate for candidate in candidates}
        ordered_ids: list[str] = []
        if preferred_model_id:
            explicit = by_id.get(preferred_model_id)
            if explicit is None or not explicit.enabled:
                raise AIConfigError(f"{explicit_error}: {preferred_model_id}")
            provider = self._settings.providers.get(explicit.provider)
            if provider is None or not provider.is_configured():
                raise AIConfigError(f"{explicit_error}: {preferred_model_id}")
            ordered_ids.append(preferred_model_id)
        if default_model and default_model not in ordered_ids:
            ordered_ids.append(default_model)
        remaining = sorted(
            (
                candidate
                for candidate in candidates
                if candidate.enabled and candidate.id not in ordered_ids
            ),
            key=lambda candidate: (candidate.priority, candidate.id),
        )
        ordered_ids.extend(candidate.id for candidate in remaining)
        targets: list[RouteTarget] = []
        for candidate_id in ordered_ids:
            candidate = by_id.get(candidate_id)
            if candidate is None or not candidate.enabled:
                continue
            provider = self._settings.providers.get(candidate.provider)
            if provider is None or not provider.is_configured():
                continue
            targets.append(
                RouteTarget(
                    candidate=candidate,
                    provider_name=candidate.provider,
                    provider=provider,
                    timeout_ms=timeout_ms,
                )
            )
        return targets

    def _resolve_tier_name(
        self, tier: TierName | None, thinking: bool
    ) -> str:
        chat = self._settings.chat
        if thinking and chat.deep_thinking_tier:  # 请求深度思考时优先走 deep 档
            name = chat.deep_thinking_tier
        elif tier:
            name = tier
        else:
            name = chat.default_tier
        if name not in ALLOWED_TIER_NAMES:
            raise AIConfigError(f"未配置的模型档位: {name}")
        return name
