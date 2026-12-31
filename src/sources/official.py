"""沪深交易所公告适配器（公开披露元数据，仅本机非商业使用）。

公开接口：OfficialSource
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from src.sources.base import BaseSource, RawItem, SourceError
from tools.http_client import HttpClientError, get_json, post_json

__all__ = ["OfficialSource"]

logger = logging.getLogger(__name__)

_SZSE_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Referer": "https://www.szse.cn/disclosure/listed/notice/index.html",
    "X-Requested-With": "XMLHttpRequest",
}
_SZSE_DOWNLOAD_BASE = "https://disc.static.szse.cn/download"
_SZSE_PAGE_SIZE = 20

_SSE_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Referer": "https://www.sse.com.cn/disclosure/listedinfo/announcement/",
}
_SSE_PAGE_SIZE = "20"
_SSE_PARAMS = {
    "isPagination": "true",
    "securityType": "0101,120100,020100,020200,120200",
    "reportType": "ALL",
    "pageHelp.pageSize": _SSE_PAGE_SIZE,
    "pageHelp.pageNo": "1",
    "pageHelp.beginPage": "1",
    "pageHelp.endPage": "5",
    "pageHelp.cacheSize": "1",
}

_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
_DATE_FORMAT = "%Y-%m-%d"


def _parse_time(value: Any, fmt: str) -> datetime:
    """解析源时间字符串为 naive datetime，交由 BaseSource 按北京时间归一。"""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("缺少有效时间")
    return datetime.strptime(value.strip(), fmt)


def _parse_szse(payload: Any) -> list[RawItem]:
    """解析深交所公告列表；仅保留标题与 PDF 直链，股票代码/简称留在 raw。"""
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise SourceError("深交所公告响应缺少 data 列表")
    result: list[RawItem] = []
    for item in payload["data"]:
        try:
            if not isinstance(item, dict):
                raise ValueError("条目不是对象")
            source_id = item.get("id") or item.get("annId")
            if isinstance(source_id, bool) or source_id is None or not str(source_id).strip():
                raise ValueError("缺少有效公告 ID")
            title = item.get("title")
            if not isinstance(title, str) or not title.strip():
                raise ValueError("缺少公告标题")
            published_at = _parse_time(item.get("publishTime"), _TIME_FORMAT)
            attach_path = item.get("attachPath")
            url = None
            if (
                item.get("attachFormat") == "PDF"
                and isinstance(attach_path, str)
                and attach_path.startswith("/")
            ):
                url = _SZSE_DOWNLOAD_BASE + attach_path
            result.append(
                RawItem(
                    source_id=str(source_id),
                    title=title,
                    content="",
                    published_at=published_at,
                    url=url,
                    raw=item,
                )
            )
        except (ValueError, TypeError) as exc:
            logger.warning("跳过无法解析的深交所公告条目: %s", exc)
    return result


def _parse_sse(payload: Any) -> list[RawItem]:
    """解析上交所公告列表；PDF 直链实测返回验证页，故 url 留空。"""
    if not isinstance(payload, dict):
        raise SourceError("上交所公告响应不是 JSON 对象")
    page = payload.get("pageHelp")
    items = page.get("data") if isinstance(page, dict) else None
    if not isinstance(items, list):
        raise SourceError("上交所公告响应缺少 pageHelp.data 列表")
    result: list[RawItem] = []
    for item in items:
        try:
            if not isinstance(item, dict):
                raise ValueError("条目不是对象")
            title = item.get("TITLE")
            if not isinstance(title, str) or not title.strip():
                raise ValueError("缺少公告标题")
            rel_url = item.get("URL")
            if not isinstance(rel_url, str) or not rel_url.strip():
                raise ValueError("缺少公告唯一路径")
            if item.get("ADDDATE"):
                published_at = _parse_time(item["ADDDATE"], _TIME_FORMAT)
            else:
                published_at = _parse_time(
                    item.get("SSEDATE") or item.get("SSEDate"), _DATE_FORMAT
                )
            result.append(
                RawItem(
                    source_id=rel_url,
                    title=title,
                    content="",
                    published_at=published_at,
                    url=None,
                    raw=item,
                )
            )
        except (ValueError, TypeError) as exc:
            logger.warning("跳过无法解析的上交所公告条目: %s", exc)
    return result


class OfficialSource(BaseSource):
    source = "official"

    def _targets(self) -> list[tuple[str, str]]:
        if self.config.endpoints:
            return list(self.config.endpoints.items())
        if self.config.endpoint.strip():
            return [("szse", self.config.endpoint)]
        return []

    def fetch(self) -> list[RawItem]:
        targets = self._targets()
        if not targets:
            raise SourceError("交易所公告未配置端点")

        result: list[RawItem] = []
        errors: list[str] = []
        for exchange, endpoint in targets:
            try:
                if exchange == "szse":
                    payload = post_json(
                        endpoint,
                        json_body={
                            "channelCode": ["listedNotice_disc"],
                            "pageSize": _SZSE_PAGE_SIZE,
                            "pageNum": 1,
                        },
                        headers=_SZSE_HEADERS,
                    )
                    result.extend(_parse_szse(payload))
                elif exchange == "sse":
                    payload = get_json(endpoint, params=_SSE_PARAMS, headers=_SSE_HEADERS)
                    result.extend(_parse_sse(payload))
                else:
                    logger.warning("跳过未知的交易所端点标识: %s", exchange)
            except (HttpClientError, SourceError) as exc:
                logger.warning("交易所公告子源失败: %s: %s", exchange, exc)
                errors.append(f"{exchange}: {exc}")

        if not result and errors:
            raise SourceError("交易所公告全部子源失败: " + "；".join(errors))
        return result
