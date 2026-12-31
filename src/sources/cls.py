"""财联社电报适配器（移动网页端内嵌数据，仅本机非商业使用）。

公开接口：ClsSource
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from typing import Any

from src.sources.base import BaseSource, RawItem, SourceError
from tools.http_client import HttpClientError, get_text

__all__ = ["ClsSource"]

logger = logging.getLogger(__name__)

_NEXT_DATA = re.compile(r"__NEXT_DATA__\s*=\s*")
_HEADERS = {"User-Agent": "Mozilla/5.0"}


def _extract_roll_data(html: str) -> list[Any]:
    """从移动网页端内嵌的 __NEXT_DATA__ 中提取电报列表。"""
    match = _NEXT_DATA.search(html)
    if match is None:
        raise SourceError("财联社电报响应缺少 __NEXT_DATA__ 内嵌数据")
    try:
        payload, _ = json.JSONDecoder().raw_decode(html[match.end():])
    except json.JSONDecodeError as exc:
        raise SourceError(f"财联社电报 __NEXT_DATA__ 解析失败: {exc}") from exc
    if not isinstance(payload, dict):
        raise SourceError("财联社电报 __NEXT_DATA__ 根节点不是对象")
    props = payload.get("props")
    state = props.get("initialState") if isinstance(props, dict) else None
    items = state.get("roll_data") if isinstance(state, dict) else None
    if not isinstance(items, list):
        raise SourceError("财联社电报响应缺少 props.initialState.roll_data")
    return items


def _parse_item(item: Any) -> RawItem:
    """解析单条电报；坏字段抛 ValueError，由调用方记警告后跳过。"""
    if not isinstance(item, dict):
        raise ValueError("条目不是对象")

    source_id = item.get("id")
    if isinstance(source_id, bool) or not isinstance(source_id, (int, str)) or not str(source_id).strip():
        raise ValueError("缺少有效 id")

    ctime = item.get("ctime")
    if isinstance(ctime, bool) or not isinstance(ctime, (int, float)) or ctime <= 0:
        raise ValueError("缺少有效 ctime")
    try:
        published_at = datetime.fromtimestamp(ctime, tz=timezone.utc)
    except (OverflowError, OSError, ValueError) as exc:
        raise ValueError(f"无效 ctime: {ctime}") from exc

    title = item.get("title") or ""
    content = item.get("content") or ""
    if not isinstance(title, str) or not isinstance(content, str):
        raise ValueError("title/content 必须是字符串")
    if not (title.strip() or content.strip()):
        raise ValueError("title 与 content 不能同时为空")

    shareurl = item.get("shareurl")
    url = shareurl if isinstance(shareurl, str) and shareurl.strip() else None
    return RawItem(
        source_id=str(source_id),
        title=title,
        content=content,
        published_at=published_at,
        url=url,
        raw=item,
    )


class ClsSource(BaseSource):
    source = "cls"

    def fetch(self) -> list[RawItem]:
        try:
            html = get_text(self.config.endpoint, headers=_HEADERS)
        except HttpClientError as exc:
            raise SourceError(f"财联社电报请求失败: {exc}") from exc

        items = _extract_roll_data(html)
        result: list[RawItem] = []
        for item in items:
            if isinstance(item, dict) and item.get("is_ad"):
                logger.debug("跳过财联社广告条目: id=%s", item.get("id"))
                continue
            try:
                result.append(_parse_item(item))
            except (ValueError, TypeError) as exc:
                logger.warning("跳过无法解析的财联社电报条目: %s", exc)
        return result
