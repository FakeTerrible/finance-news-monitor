"""核心数据模型与不变量校验。

公开接口：
- Sentiment / SourceKind：类型别名
- DISCLAIMER：固定免责声明
- Message：归一化后的原始消息
- StockImpact：单只个股的影响判定与依据
- AnalysisResult：单条消息的分析结论
- build_message_id：生成稳定的消息唯一 ID，供采集层调用
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from typing import Literal

__all__ = [
    "Sentiment",
    "SourceKind",
    "DISCLAIMER",
    "Message",
    "StockImpact",
    "AnalysisResult",
    "Row",
    "build_message_id",
]

Sentiment = Literal["bullish", "bearish", "neutral"]
SourceKind = Literal["cls", "eastmoney", "official"]

DISCLAIMER = "仅供参考，不构成投资建议。市场有风险，投资需谨慎。"

_VALID_SENTIMENTS = frozenset({"bullish", "bearish", "neutral"})
_VALID_SOURCES = frozenset({"cls", "eastmoney", "official"})


def _require_aware(name: str, value: datetime) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} 必须是带时区的 datetime")


def build_message_id(
    source: str,
    source_id: str | None = None,
    *,
    published_at: datetime | None = None,
    title: str = "",
    content: str = "",
) -> str:
    """生成稳定的消息唯一 ID，供 SQLite 去重。"""
    if source_id:
        payload = f"{source}|{source_id}"
    elif published_at is not None and (title or content):
        _require_aware("published_at", published_at)
        utc_iso = published_at.astimezone(timezone.utc).isoformat()
        payload = f"{source}|{utc_iso}|{title}|{content}"
    else:
        raise ValueError("缺少源内 ID，且未提供发布时间与标题/正文")
    return sha256(payload.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class Message:
    """采集层归一化后的消息；分析层只读，不修改。"""

    id: str
    source: SourceKind
    title: str
    content: str
    published_at: datetime
    fetched_at: datetime
    url: str | None
    raw: dict | None = None

    def __post_init__(self) -> None:
        if not self.id:
            raise ValueError("Message.id 不能为空")
        if self.source not in _VALID_SOURCES:
            raise ValueError(f"不支持的消息来源: {self.source!r}")
        if not (self.title.strip() or self.content.strip()):
            raise ValueError("Message.title 与 content 不能同时为空")
        _require_aware("published_at", self.published_at)
        _require_aware("fetched_at", self.fetched_at)


@dataclass(frozen=True)
class StockImpact:
    """单只个股的影响判定与可追溯依据。score 是规则匹配强度，非概率。"""

    code: str
    name: str
    direction: Sentiment
    matched_terms: tuple[str, ...]
    reason: str
    score: float

    def __post_init__(self) -> None:
        if len(self.code) != 6 or not self.code.isdigit():
            raise ValueError(f"股票代码必须为 6 位数字: {self.code!r}")
        if not self.name.strip():
            raise ValueError("StockImpact.name 不能为空")
        if self.direction not in _VALID_SENTIMENTS:
            raise ValueError(f"不支持的影响方向: {self.direction!r}")
        if not self.reason.strip():
            raise ValueError("StockImpact.reason 不能为空")
        if not 0.0 <= self.score <= 1.0:
            raise ValueError(f"StockImpact.score 必须在 0.0~1.0 之间: {self.score!r}")


@dataclass(frozen=True)
class AnalysisResult:
    """单条消息的分析结论；disclaimer 固定且不可置空。"""

    message_id: str
    sentiment: Sentiment
    hits: tuple[StockImpact, ...]
    matched_terms: tuple[str, ...]
    reason: str
    rule_version: str
    disclaimer: str
    analyzed_at: datetime

    def __post_init__(self) -> None:
        if not self.message_id:
            raise ValueError("AnalysisResult.message_id 不能为空")
        if self.sentiment not in _VALID_SENTIMENTS:
            raise ValueError(f"不支持的消息情绪: {self.sentiment!r}")
        if not self.reason.strip():
            raise ValueError("AnalysisResult.reason 不能为空")
        if not self.rule_version.strip():
            raise ValueError("AnalysisResult.rule_version 不能为空")
        if self.disclaimer != DISCLAIMER:
            raise ValueError("AnalysisResult.disclaimer 必须使用固定文案 DISCLAIMER")
        codes = [hit.code for hit in self.hits]
        if len(set(codes)) != len(codes):
            raise ValueError("AnalysisResult.hits 不能包含重复股票代码")
        _require_aware("analyzed_at", self.analyzed_at)


@dataclass(frozen=True)
class Row:
    """展示层单行数据：消息及其分析结果（可为 None）。"""

    message: Message
    analysis: AnalysisResult | None = None
