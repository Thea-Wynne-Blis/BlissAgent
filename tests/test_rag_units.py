"""重构抽出的纯函数与不可变配置的单元测试。"""

import pytest
from pydantic import ValidationError

from blissagent.common.errors import AppError
from blissagent.rag.service.question import normalize_question
from blissagent.rag.service.ranking import select_ranked_hits
from blissagent.rag.service.streaming import RagEventType, encode_sse
from blissagent.rag.vector_store import VectorHit
from tests.ai_support import make_settings


def _hit(chunk_id: str, score: float) -> VectorHit:
    return VectorHit(
        chunk_id=chunk_id,
        document_id="doc-1",
        knowledge_base_id="kb-1",
        score=score,
    )


def test_normalize_question_trims_and_enforces_limit():
    assert normalize_question("  什么是 RAG？  ", max_chars=100) == "什么是 RAG？"

    with pytest.raises(AppError) as empty:
        normalize_question("   ", max_chars=100)
    assert empty.value.message == "问题不能为空"

    with pytest.raises(AppError) as too_long:
        normalize_question("x" * 101, max_chars=100)
    assert too_long.value.message == "问题长度超过限制"


def test_select_ranked_hits_without_keyword_uses_vector_order():
    hits = [_hit("a", 0.9), _hit("b", 0.8), _hit("c", 0.7)]

    ranked = select_ranked_hits(
        vector_hits=hits,
        keyword_ids=[],
        rrf_k=60,
        limit=2,
    )

    assert [item.chunk_id for item in ranked] == ["a", "b"]
    assert ranked[0].score == pytest.approx(0.9)


def test_select_ranked_hits_fuses_with_rrf_and_sorts_by_score():
    vector_hits = [_hit("a", 0.9), _hit("b", 0.8)]

    ranked = select_ranked_hits(
        vector_hits=vector_hits,
        keyword_ids=["b", "c"],
        rrf_k=60,
        limit=3,
    )

    assert [item.chunk_id for item in ranked] == ["b", "a", "c"]
    assert ranked[0].score == pytest.approx(1 / 62 + 1 / 61)
    assert ranked[1].score == pytest.approx(1 / 61)
    assert ranked[2].score == pytest.approx(1 / 62)


def test_select_ranked_hits_returns_empty_when_limit_is_not_positive():
    assert (
        select_ranked_hits(
            vector_hits=[_hit("a", 0.9)],
            keyword_ids=["a"],
            rrf_k=60,
            limit=0,
        )
        == []
    )


def test_encode_sse_keeps_event_name_and_chinese_payload():
    frame = encode_sse(RagEventType.MESSAGE, {"content": "你好"})

    assert frame == 'event: message\ndata: {"content": "你好"}\n\n'


def test_ai_settings_and_providers_are_immutable():
    settings = make_settings()

    with pytest.raises(ValidationError):
        settings.chat.default_tier = "fast"
    with pytest.raises(ValidationError):
        settings.providers["p1"].api_key = "changed"
