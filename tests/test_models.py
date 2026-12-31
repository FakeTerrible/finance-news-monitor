from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone

import pytest

from src.core.models import (
    DISCLAIMER,
    AnalysisResult,
    Message,
    StockImpact,
    build_message_id,
)

UTC = timezone.utc
CST = timezone(timedelta(hours=8))
T1 = datetime(2026, 12, 25, 4, 0, tzinfo=UTC)
T2 = datetime(2026, 12, 25, 4, 0, 30, tzinfo=UTC)


def make_message(**overrides):
    data = dict(
        id="abc123",
        source="cls",
        title="某上市公司中标重大项目",
        content="公司公告中标金额约 10 亿元。",
        published_at=T1,
        fetched_at=T2,
        url="https://example.com/news/1",
        raw={"id": 1},
    )
    data.update(overrides)
    return Message(**data)


def make_impact(**overrides):
    data = dict(
        code="600519",
        name="示例股份",
        direction="bullish",
        matched_terms=("中标",),
        reason="命中『中标』，映射至示例板块",
        score=0.8,
    )
    data.update(overrides)
    return StockImpact(**data)


def make_result(**overrides):
    data = dict(
        message_id="abc123",
        sentiment="bullish",
        hits=(make_impact(),),
        matched_terms=("中标",),
        reason="命中利好词典『中标』",
        rule_version="1.0.0",
        disclaimer=DISCLAIMER,
        analyzed_at=T2,
    )
    data.update(overrides)
    return AnalysisResult(**data)


def test_message_construction_and_defaults():
    msg = make_message(raw=None)
    assert msg.raw is None
    assert msg.published_at.tzinfo is UTC
    assert msg.fetched_at == T2


def test_models_are_frozen():
    with pytest.raises(FrozenInstanceError):
        make_message().title = "改写"
    with pytest.raises(FrozenInstanceError):
        make_impact().score = 0.1
    with pytest.raises(FrozenInstanceError):
        make_result().sentiment = "bearish"


@pytest.mark.parametrize(
    "overrides",
    [
        {"id": ""},
        {"source": "unknown"},
        {"title": "  ", "content": ""},
        {"published_at": datetime(2026, 12, 25, 12, 0)},
        {"fetched_at": datetime(2026, 12, 25, 12, 0)},
    ],
)
def test_message_rejects_invalid_invariants(overrides):
    with pytest.raises(ValueError):
        make_message(**overrides)


def test_build_message_id_is_stable_and_source_scoped():
    id_a = build_message_id("cls", "1001")
    assert id_a == build_message_id("cls", "1001")
    assert len(id_a) == 16
    assert id_a != build_message_id("eastmoney", "1001")


def test_build_message_id_normalizes_timezone():
    utc_id = build_message_id(
        "official", published_at=T1, title="公告", content="正文"
    )
    cst_id = build_message_id(
        "official",
        published_at=T1.astimezone(CST),
        title="公告",
        content="正文",
    )
    assert utc_id == cst_id


def test_build_message_id_requires_fallback_input():
    with pytest.raises(ValueError):
        build_message_id("cls")
    with pytest.raises(ValueError):
        build_message_id("cls", published_at=datetime(2026, 12, 25, 12, 0), title="公告")
    assert len(build_message_id("cls", published_at=T1, content="正文")) == 16


def test_stock_impact_construction():
    impact = make_impact()
    assert impact.direction == "bullish"
    assert impact.matched_terms == ("中标",)


@pytest.mark.parametrize(
    "overrides",
    [
        {"code": "60051"},
        {"code": "60051A"},
        {"name": " "},
        {"direction": "positive"},
        {"reason": ""},
        {"score": -0.01},
        {"score": 1.01},
    ],
)
def test_stock_impact_rejects_invalid_invariants(overrides):
    with pytest.raises(ValueError):
        make_impact(**overrides)


def test_analysis_result_construction():
    result = make_result()
    assert result.disclaimer == DISCLAIMER
    assert len(result.hits) == 1


@pytest.mark.parametrize(
    "overrides",
    [
        {"message_id": ""},
        {"sentiment": "positive"},
        {"reason": " "},
        {"rule_version": ""},
        {"disclaimer": "仅供参考"},
        {"hits": (make_impact(code="600519"), make_impact(code="600519"))},
        {"analyzed_at": datetime(2026, 12, 25, 12, 0)},
    ],
)
def test_analysis_result_rejects_invalid_invariants(overrides):
    with pytest.raises(ValueError):
        make_result(**overrides)


def test_analysis_result_allows_empty_hits():
    result = make_result(sentiment="neutral", hits=(), matched_terms=())
    assert result.hits == ()
