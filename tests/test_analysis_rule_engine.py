from datetime import datetime, timezone

from src.analysis.lexicon import Lexicon, StockRef, TermRule, load_lexicon
from src.analysis.rule_engine import analyze
from src.core.config import load_config
from src.core.models import DISCLAIMER, Message
from pathlib import Path

UTC = timezone.utc
NOW = datetime(2026, 12, 25, 5, 0, tzinfo=UTC)
ROOT = Path(__file__).resolve().parent.parent


def make_message(title="", content="", msg_id="m1"):
    return Message(
        id=msg_id,
        source="eastmoney",
        title=title,
        content=content,
        published_at=NOW,
        fetched_at=NOW,
        url=None,
        raw=None,
    )


def small_lexicon():
    return Lexicon(
        version="0.1.0",
        bullish=(TermRule("中标", 0.8), TermRule("业绩预增", 0.9)),
        bearish=(TermRule("立案调查", 0.95), TermRule("处罚", 0.8)),
        negations=("尚未", "未", "没有"),
        sector_keywords={"半导体": ("芯片", "晶圆"), "白酒": ("白酒", "茅台")},
        stocks=(
            StockRef("688981", "中芯国际", ("半导体",)),
            StockRef("002371", "北方华创", ("半导体",)),
            StockRef("600519", "贵州茅台", ("白酒",)),
        ),
    )


def test_bullish_with_sector_mapping():
    msg = make_message("芯片企业中标重大项目", "相关订单金额可观")
    result = analyze(msg, small_lexicon(), analyzed_at=NOW)
    assert result.sentiment == "bullish"
    assert result.message_id == "m1"
    assert "中标" in result.matched_terms
    assert {h.code for h in result.hits} == {"688981", "002371"}
    assert all(h.direction == "bullish" for h in result.hits)
    assert all("芯片" in h.reason and "启发式" in h.reason for h in result.hits)
    assert result.disclaimer == DISCLAIMER
    assert result.rule_version == "0.1.0"
    assert result.analyzed_at == NOW
    assert result.reason
    assert msg.title == "芯片企业中标重大项目"


def test_bearish_with_sector_mapping():
    result = analyze(make_message("白酒企业被立案调查"), small_lexicon(), analyzed_at=NOW)
    assert result.sentiment == "bearish"
    assert [h.code for h in result.hits] == ["600519"]
    assert result.hits[0].direction == "bearish"


def test_negation_suppresses_terms():
    result = analyze(make_message("公司尚未中标该项目"), small_lexicon(), analyzed_at=NOW)
    assert result.sentiment == "neutral"
    assert result.hits == ()
    assert result.matched_terms == ()
    assert result.reason == "未命中情绪词典"


def test_future_is_not_treated_as_negation():
    result = analyze(make_message("未来中标芯片订单"), small_lexicon(), analyzed_at=NOW)
    assert result.sentiment == "bullish"
    assert "中标" in result.matched_terms


def test_sector_hit_without_sentiment():
    result = analyze(make_message("白酒行业动态"), small_lexicon(), analyzed_at=NOW)
    assert result.sentiment == "neutral"
    assert [h.code for h in result.hits] == ["600519"]
    assert result.hits[0].direction == "neutral"


def test_sentiment_without_sector_has_no_stock_hits():
    result = analyze(make_message("公司业绩预增"), small_lexicon(), analyzed_at=NOW)
    assert result.sentiment == "bullish"
    assert result.hits == ()


def test_direct_stock_name_mention():
    result = analyze(make_message("中芯国际获批新产线"), small_lexicon(), analyzed_at=NOW)
    assert "688981" in {h.code for h in result.hits}
    assert "中芯国际" in result.hits[0].matched_terms


def test_hits_sorted_by_score_then_code():
    result = analyze(make_message("贵州茅台中标芯片项目"), small_lexicon(), analyzed_at=NOW)
    codes = [h.code for h in result.hits]
    assert codes == ["600519", "002371", "688981"]


def test_analyze_with_shipped_lexicon():
    cfg = load_config(ROOT / "config/settings.json")
    lex = load_lexicon(cfg.analysis)
    result = analyze(make_message("半导体企业中标", "涉及芯片与晶圆产线"), lex, analyzed_at=NOW)
    assert result.sentiment == "bullish"
    assert {h.code for h in result.hits} == {"688981", "002371"}
    assert result.rule_version == cfg.analysis.rule_version
