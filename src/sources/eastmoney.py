"""东方财富 7x24 快讯适配器（网页端接口，仅本机非商业使用）。

公开接口：EastmoneySource
"""

from __future__ import annotations

import logging
import time
from datetime import datetime

from src.sources.base import BaseSource, RawItem, SourceError
from tools.http_client import HttpClientError, get_json

__all__ = ["EastmoneySource"]

logger = logging.getLogger(__name__)

_PAGE_SIZE = 20
_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"


class EastmoneySource(BaseSource):
    source = "eastmoney"

    def fetch(self) -> list[RawItem]:
        params = {
            "client": "web",
            "biz": "web_724",
            "fastColumn": "102",
            "sortEnd": "",
            "pageSize": str(_PAGE_SIZE),
            "req_trace": str(int(time.time() * 1000)),
        }
        try:
            payload = get_json(self.config.endpoint, params=params)
        except HttpClientError as exc:
            raise SourceError(f"东方财富快讯请求失败: {exc}") from exc

        if not isinstance(payload, dict) or str(payload.get("code")) != "1":
            code = payload.get("code") if isinstance(payload, dict) else type(payload).__name__
            raise SourceError(f"东方财富快讯响应异常: code={code!r}")
        data = payload.get("data")
        items = data.get("fastNewsList") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise SourceError("东方财富快讯响应缺少 data.fastNewsList")

        result: list[RawItem] = []
        for item in items:
            try:
                if not isinstance(item, dict):
                    raise ValueError("条目不是对象")
                result.append(
                    RawItem(
                        source_id=str(item["code"]) if item.get("code") else None,
                        title=item.get("title") or "",
                        content=item.get("summary") or "",
                        published_at=datetime.strptime(item["showTime"], _TIME_FORMAT),
                        url=None,
                        raw=item,
                    )
                )
            except (KeyError, ValueError, TypeError) as exc:
                logger.warning("跳过无法解析的东财快讯条目: %s", exc)
        return result
