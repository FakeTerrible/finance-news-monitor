import json
import logging
from datetime import datetime, timezone

import pytest

import src.sources.cls as cls_module
from src.core.config import SourceConfig
from src.core.models import build_message_id
from src.sources.base import SourceError
from src.sources.cls import ClsSource
from tools.http_client import HttpClientError

CONFIG = SourceConfig(enabled=True, endpoint="https://m.cls.cn/telegraph")
NOW = datetime(2026, 12, 27, 5, 20, tzinfo=timezone.utc)
PUBLISHED = datetime(2026, 12, 27, 5, 11, 43, tzinfo=timezone.utc)


def sample_item(
    item_id=2573629,
    title="全年突破2.5万亿元 A股年末掀起分红潮",
    content="财联社12月27日电，A股年末掀起分红潮。",
    ctime=None,
    shareurl="https://api3.cls.cn/share/article/2573629?os=&sv=8.4.4&app=CailianpressWap",
    is_ad=0,
):
    return {
        "id": item_id,
        "title": title,
        "content": content,
        "ctime": PUBLISHED.timestamp() if ctime is None else ctime,
        "shareurl": shareurl,
        "is_ad": is_ad,
        "level": "C",
    }


def sample_html(items=None, *, marker="__NEXT_DATA__ = "):
    roll_data = items if items is not None else [sample_item()]
    payload = {"props": {"initialState": {"roll_data": roll_data}}}
    return f"<html><script>{marker}{json.dumps(payload, ensure_ascii=False)};</script></html>"


def test_fetch_parses_headers_and_items(monkeypatch):
    captured = {}

    def fake_get_text(url, *, headers=None):
        captured.update(url=url, headers=headers)
        return sample_html([sample_item(), sample_item(item_id=2573628, title="另一条")])

    monkeypatch.setattr(cls_module, "get_text", fake_get_text)
    items = ClsSource(CONFIG).fetch()
    assert len(items) == 2
    assert items[0].source_id == "2573629"
    assert items[0].title == "全年突破2.5万亿元 A股年末掀起分红潮"
    assert items[0].content == "财联社12月27日电，A股年末掀起分红潮。"
    assert items[0].published_at == PUBLISHED
    assert items[0].url == sample_item()["shareurl"]
    assert items[0].raw["level"] == "C"
    assert captured["url"] == CONFIG.endpoint
    assert "User-Agent" in captured["headers"]


def test_fetch_messages_end_to_end(monkeypatch):
    monkeypatch.setattr(cls_module, "get_text", lambda url, **kw: sample_html())
    msgs = ClsSource(CONFIG).fetch_messages(now=NOW)
    assert len(msgs) == 1
    msg = msgs[0]
    assert msg.source == "cls"
    assert msg.id == build_message_id("cls", "2573629")
    assert msg.published_at == PUBLISHED
    assert msg.fetched_at == NOW


def test_empty_title_parsed_by_fetch_but_skipped_by_fetch_messages(monkeypatch, caplog):
    item = sample_item(title="")
    monkeypatch.setattr(
        cls_module, "get_text", lambda url, **kw: sample_html([item, sample_item(item_id=2573630)])
    )
    source = ClsSource(CONFIG)
    assert source.fetch()[0].title == ""
    with caplog.at_level(logging.WARNING, logger="src.sources.base"):
        msgs = source.fetch_messages(now=NOW)
    assert len(msgs) == 1
    assert msgs[0].title != ""
    assert "标题为空" in caplog.text


def test_missing_shareurl_becomes_none(monkeypatch):
    item = sample_item(shareurl=None)
    monkeypatch.setattr(cls_module, "get_text", lambda url, **kw: sample_html([item]))
    assert ClsSource(CONFIG).fetch()[0].url is None


def test_bad_items_are_skipped_with_warning(monkeypatch, caplog):
    broken = [
        {"id": 1, "title": "缺时间", "content": "正文"},
        {"id": 2, "title": "坏时间", "content": "正文", "ctime": -1},
        {"id": 3, "title": "", "content": "", "ctime": PUBLISHED.timestamp()},
        "not-a-dict",
    ]
    monkeypatch.setattr(
        cls_module, "get_text", lambda url, **kw: sample_html(broken + [sample_item()])
    )
    with caplog.at_level(logging.WARNING, logger="src.sources.cls"):
        items = ClsSource(CONFIG).fetch()
    assert len(items) == 1
    assert items[0].source_id == "2573629"
    assert caplog.text.count("跳过无法解析的财联社电报条目") == 4


def test_ad_item_is_skipped(monkeypatch, caplog):
    ad = sample_item(item_id=99999, is_ad=1)
    monkeypatch.setattr(cls_module, "get_text", lambda url, **kw: sample_html([ad, sample_item()]))
    with caplog.at_level(logging.WARNING, logger="src.sources.cls"):
        items = ClsSource(CONFIG).fetch()
    assert len(items) == 1
    assert items[0].source_id == "2573629"
    assert "跳过无法解析" not in caplog.text


@pytest.mark.parametrize("html", [
    "<html>no embedded data</html>",
    "<html><script>__NEXT_DATA__ = {bad json};</script></html>",
    "<html><script>__NEXT_DATA__ = [1, 2];</script></html>",
    sample_html([]).replace('"roll_data"', '"other_data"'),
    '<html><script>__NEXT_DATA__  =  {"props": {"initialState": {"roll_data": "bad"}}};</script></html>',
])
def test_invalid_response_raises_source_error(monkeypatch, html):
    monkeypatch.setattr(cls_module, "get_text", lambda url, **kw: html)
    with pytest.raises(SourceError):
        ClsSource(CONFIG).fetch()


def test_http_failure_wrapped_as_source_error(monkeypatch):
    def fail(url, **kw):
        raise HttpClientError("连接超时")

    monkeypatch.setattr(cls_module, "get_text", fail)
    with pytest.raises(SourceError, match="连接超时"):
        ClsSource(CONFIG).fetch()


def test_empty_list(monkeypatch):
    monkeypatch.setattr(cls_module, "get_text", lambda url, **kw: sample_html([]))
    assert ClsSource(CONFIG).fetch() == []
