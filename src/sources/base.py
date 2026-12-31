"""消息源适配器基类与归一化契约。

公开接口：
- SourceError：源级可预期失败
- RawItem：单条源原始记录
- BaseSource：适配器抽象基类，fetch_messages 为统一归一化模板方法
- normalize_published_at：将源发布时间归一为 UTC aware
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from src.core.config import SourceConfig
from src.core.models import Message, SourceKind, build_message_id

__all__ = [
    "SourceError",
    "RawItem",
    "BaseSource",
    "normalize_published_at",
]

logger = logging.getLogger(__name__)

_BEIJING = timezone(timedelta(hours=8), name="Asia/Shanghai")
_VALID_SOURCES = frozenset({"cls", "eastmoney", "official"})


class SourceError(Exception):
    """源级可预期失败（网络、解析、协议异常）。"""


@dataclass(frozen=True)
class RawItem:
    source_id: str | None
    title: str
    content: str
    published_at: datetime
    url: str | None = None
    raw: dict | None = None


def normalize_published_at(value: datetime) -> datetime:
    """归一为 UTC aware；naive datetime 按北京时间解释。"""
    if not isinstance(value, datetime):
        raise ValueError("published_at 必须是 datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=_BEIJING).astimezone(timezone.utc)
    return value.astimezone(timezone.utc)


class BaseSource(ABC):
    """所有消息源适配器的统一契约；子类只负责协议请求与字段解析。"""

    source: SourceKind

    def __init__(self, config: SourceConfig) -> None:
        if not isinstance(config, SourceConfig):
            raise ValueError("config 必须是 SourceConfig")
        if getattr(type(self), "source", None) not in _VALID_SOURCES:
            raise ValueError(f"适配器未声明有效的 source: {self.source!r}")
        self.config = config

    @abstractmethod
    def fetch(self) -> list[RawItem]:
        """拉取该源最新一页的原始记录，不做去重与情绪判断。"""

    def fetch_messages(self, *, now: datetime | None = None) -> list[Message]:
        """将 fetch() 的结果统一归一化为 Message；坏条目记警告后跳过。"""
        fetched_at = normalize_published_at(now or datetime.now(timezone.utc))
        messages: list[Message] = []
        for item in self.fetch():
            try:
                if not isinstance(item.title, str) or not item.title.strip():
                    raise ValueError("标题为空")
                published_at = normalize_published_at(item.published_at)
                message_id = build_message_id(
                    self.source,
                    item.source_id,
                    published_at=published_at,
                    title=item.title,
                    content=item.content,
                )
                messages.append(
                    Message(
                        id=message_id,
                        source=self.source,
                        title=item.title,
                        content=item.content,
                        published_at=published_at,
                        fetched_at=fetched_at,
                        url=item.url,
                        raw=item.raw,
                    )
                )
            except (ValueError, TypeError) as exc:
                logger.warning(
                    "跳过无法归一化的消息: source=%s, error=%s",
                    self.source,
                    exc,
                )
        return messages
