import logging
from datetime import datetime, timezone

import pytest

import src.sources.eastmoney as eastmoney_module
from src.core.config import SourceConfig
from src.core.models import build_message_id
from src.sources.base import SourceError
from src.sources.eastmoney import EastmoneySource
from tools.http_client import HttpClientError

CONFIG = SourceConfig(
    enabled=True, endpoint="https://np-weblist.eastmoney.com/comm/web/getFastNewsList"
)
NOW = datetime(2026, 12, 25, 5, 20, tzinfo=timezone.utc)


def sample_item(code="202612253964262632", title="科创50指数跌幅扩大", summary="跌幅扩大至3%"):
    return {
        "code": code,
        "title": title,
        "summary": summary,
        "showTime": "2026-12-25 13:10:35",
        "stockList": ["90.BK0506"],
    }


def sample_payload(items=None):
    return {"code": "1", "message": "success", "data": {"fastNewsList": items if items is not None else [sample_item()]}}


def test_fetch_parses_params_and_items(monkeypatch):
    captured = {}

    def fake_get_json(url, *, params=None):
        captured.update(url=url, params=params)
        return sample_payload([sample_item(), sample_item(code="202612253964262778", title="另一条")])

    monkeypatch.setattr(eastmoney_module, "get_json", fake_get_json)
    items = EastmoneySource(CONFIG).fetch()
    assert len(items) == 2
    assert items[0].source_id == "202612253964262632"
    assert items[0].title == "科创50指数跌幅扩大"
    assert items[0].content == "跌幅扩大至3%"
    assert items[0].published_at == datetime(2026, 12, 25, 13, 10, 35)
    assert items[0].url is None
    assert items[0].raw["stockList"] == ["90.BK0506"]
    assert captured["url"] == CONFIG.endpoint
    assert captured["params"]["biz"] == "web_724"
    assert captured["params"]["fastColumn"] == "102"
    assert captured["params"]["req_trace"].isdigit()


def test_fetch_messages_end_to_end(monkeypatch):
    monkeypatch.setattr(eastmoney_module, "get_json", lambda url, **kw: sample_payload())
    msgs = EastmoneySource(CONFIG).fetch_messages(now=NOW)
    assert len(msgs) == 1
    msg = msgs[0]
    assert msg.source == "eastmoney"
    assert msg.id == build_message_id("eastmoney", "202612253964262632")
    assert msg.published_at == datetime(2026, 12, 25, 5, 10, 35, tzinfo=timezone.utc)
    assert msg.fetched_at == NOW


def test_bad_item_is_skipped_with_warning(monkeypatch, caplog):
    broken = {"code": "bad", "title": "缺时间字段", "summary": "正文"}
    monkeypatch.setattr(
        eastmoney_module, "get_json", lambda url, **kw: sample_payload([broken, sample_item()])
    )
    with caplog.at_level(logging.WARNING, logger="src.sources.eastmoney"):
        items = EastmoneySource(CONFIG).fetch()
    assert len(items) == 1
    assert items[0].source_id == "202612253964262632"
    assert "跳过无法解析的东财快讯条目" in caplog.text


@pytest.mark.parametrize("payload", [
    {"code": "0", "message": "error"},
    ["not", "a", "dict"],
    {"code": "1", "data": None},
    {"code": "1", "data": {"fastNewsList": "bad"}},
])
def test_invalid_response_raises_source_error(monkeypatch, payload):
    monkeypatch.setattr(eastmoney_module, "get_json", lambda url, **kw: payload)
    with pytest.raises(SourceError):
        EastmoneySource(CONFIG).fetch()


def test_http_failure_wrapped_as_source_error(monkeypatch):
    def fail(url, **kw):
        raise HttpClientError("连接超时")

    monkeypatch.setattr(eastmoney_module, "get_json", fail)
    with pytest.raises(SourceError, match="连接超时"):
        EastmoneySource(CONFIG).fetch()


def test_empty_list(monkeypatch):
    monkeypatch.setattr(eastmoney_module, "get_json", lambda url, **kw: sample_payload([]))
    assert EastmoneySource(CONFIG).fetch() == []
