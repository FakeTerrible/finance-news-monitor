"""纯规则情绪与个股影响引擎（关键词 + 板块映射的启发式结果）。

公开接口：analyze
"""

from __future__ import annotations

from datetime import datetime, timezone

from src.analysis.lexicon import Lexicon, TermRule
from src.core.models import AnalysisResult, DISCLAIMER, Message, Sentiment, StockImpact

__all__ = ["analyze"]

_NEGATION_WINDOW = 3
_LABELS = {"bullish": "利好", "bearish": "利空", "neutral": "中性"}


def _is_negated(text: str, start: int, negations: tuple[str, ...]) -> bool:
    window_start = max(0, start - _NEGATION_WINDOW)
    window = text[window_start:start]
    for neg in negations:
        idx = window.find(neg)
        while idx != -1:
            abs_pos = window_start + idx
            if neg == "未" and text[abs_pos + 1:abs_pos + 2] == "来":
                idx = window.find(neg, idx + 1)
                continue  # "未来"不是否定
            return True
    return False


def _find_unnegated(text: str, term: str, negations: tuple[str, ...]) -> bool:
    start = 0
    while True:
        pos = text.find(term, start)
        if pos == -1:
            return False
        if not _is_negated(text, pos, negations):
            return True
        start = pos + 1


def _scan_terms(
    text: str, rules: tuple[TermRule, ...], negations: tuple[str, ...]
) -> list[tuple[str, float]]:
    return [
        (rule.term, rule.weight)
        for rule in rules
        if _find_unnegated(text, rule.term, negations)
    ]


def _scan_sectors(text: str, lexicon: Lexicon) -> dict[str, tuple[str, ...]]:
    matched: dict[str, tuple[str, ...]] = {}
    for sector, keywords in lexicon.sector_keywords.items():
        hits = tuple(
            kw for kw in keywords if _find_unnegated(text, kw, lexicon.negations)
        )
        if hits:
            matched[sector] = hits
    return matched


def analyze(
    message: Message, lexicon: Lexicon, *, analyzed_at: datetime | None = None
) -> AnalysisResult:
    """对单条消息判定情绪并映射可能受影响的个股。只读 message，不访问外部资源。"""
    text = f"{message.title} {message.content}"
    bullish_hits = _scan_terms(text, lexicon.bullish, lexicon.negations)
    bearish_hits = _scan_terms(text, lexicon.bearish, lexicon.negations)
    bull_score = sum(w for _, w in bullish_hits)
    bear_score = sum(w for _, w in bearish_hits)

    if bull_score > bear_score:
        sentiment: Sentiment = "bullish"
        dominant = bull_score
    elif bear_score > bull_score:
        sentiment = "bearish"
        dominant = bear_score
    else:
        sentiment = "neutral"
        dominant = 0.0

    message_terms = tuple(dict.fromkeys(
        [term for term, _ in bullish_hits] + [term for term, _ in bearish_hits]
    ))
    bull_text = "、".join(term for term, _ in bullish_hits)
    bear_text = "、".join(term for term, _ in bearish_hits)
    if bull_text or bear_text:
        reason = f"命中利好词「{bull_text}」；命中利空词「{bear_text}」"
    else:
        reason = "未命中情绪词典"

    matched_sectors = _scan_sectors(text, lexicon)
    stocks_by_sector: dict[str, list] = {}
    for stock in lexicon.stocks:
        for sector in stock.sectors:
            stocks_by_sector.setdefault(sector, []).append(stock)

    candidates: dict[str, object] = {}
    for sector in matched_sectors:
        for stock in stocks_by_sector.get(sector, ()):
            candidates[stock.code] = stock
    for stock in lexicon.stocks:
        if stock.name in text:
            candidates[stock.code] = stock

    impacts: list[StockImpact] = []
    for stock in candidates.values():
        sector_hits = tuple(dict.fromkeys(
            kw for sector in stock.sectors for kw in matched_sectors.get(sector, ())
        ))
        name_hit = stock.name in text
        score = min(1.0, dominant + 0.1 * len(sector_hits) + (0.2 if name_hit else 0.0))
        impact_terms = tuple(dict.fromkeys(
            list(message_terms) + list(sector_hits) + ([stock.name] if name_hit else [])
        ))
        parts = []
        if message_terms:
            parts.append(f"{_LABELS[sentiment]}词「{'、'.join(message_terms)}」")
        hit_sectors = sorted(set(stock.sectors) & set(matched_sectors))
        if hit_sectors and sector_hits:
            parts.append(f"板块「{'、'.join(hit_sectors)}」命中「{'、'.join(sector_hits)}」")
        if name_hit:
            parts.append(f"正文提及「{stock.name}」")
        impacts.append(
            StockImpact(
                code=stock.code,
                name=stock.name,
                direction=sentiment,
                matched_terms=impact_terms,
                reason="；".join(parts) + "；关键词与板块映射的启发式结果",
                score=score,
            )
        )
    impacts.sort(key=lambda item: (-item.score, item.code))

    return AnalysisResult(
        message_id=message.id,
        sentiment=sentiment,
        hits=tuple(impacts),
        matched_terms=message_terms,
        reason=reason,
        rule_version=lexicon.version,
        disclaimer=DISCLAIMER,
        analyzed_at=analyzed_at or datetime.now(timezone.utc),
    )
