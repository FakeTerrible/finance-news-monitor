import logging
from datetime import datetime, timedelta, timezone

import pytest

from src.core.config import SourceConfig
from src.core.models import build_message_id
from src.sources.base import BaseSource, RawItem, SourceError, normalize_published_at

UTC = timezone.utc
CST = timezone(timedelta(hours=8))
NOW = datetime(2026, 12, 25, 5, 0, 0, tzinfo=UTC)
CONFIG = SourceConfig(enabled=True, endpoint="https://example.com/feed")


class FakeSource(BaseSource):
    source = "cls"

    def __init__(self, config=CONFIG, items=None, error=None):
        super().__init__(config)
        self._items = items if items is not None else []
        self._error = error

    def fetch(self) -> list[RawItem]:
        if self._error is not None:
            raise self._error
        return self._items


def good_item(**overrides):
    data = dict(
        source_id="1001",
        title="某公司中标",
        content="中标金额约 10 亿元",
        published_at=datetime(2026, 12, 25, 12, 0, 0),  # naive 北京时间
        url="https://example.com/news/1001",
        raw={"id": "1001"},
    )
    data.update(overrides)
    return RawItem(**data)


def test_base_source_is_abstract():
    with pytest.raises(TypeError):
        BaseSource(CONFIG)


def test_normalize_published_at_naive_beijing_to_utc():
    assert normalize_published_at(datetime(2026, 12, 25, 12, 0)) == datetime(
        2026, 12, 25, 4, 0, tzinfo=UTC
    )


def test_normalize_published_at_aware_to_utc():
    assert normalize_published_at(datetime(2026, 12, 25, 12, 0, tzinfo=CST)) == datetime(
        2026, 12, 25, 4, 0, tzinfo=UTC
    )


def test_normalize_published_at_rejects_non_datetime():
    with pytest.raises(ValueError):
        normalize_published_at("2026-12-25 12:00:00")


def test_fetch_messages_normalizes_and_preserves_order():
    item_a = good_item(source_id="1001")
    item_b = good_item(
        source_id=None,
        title="另一条快讯",
        content="正文内容",
        published_at=datetime(2026, 12, 25, 4, 10, tzinfo=UTC),
        url=None,
        raw=None,
    )
    msgs = FakeSource(items=[item_a, item_b]).fetch_messages(now=NOW)
    assert len(msgs) == 2
    first, second = msgs
    assert first.id == build_message_id("cls", "1001")
    assert first.source == "cls"
    assert first.published_at == datetime(2026, 12, 25, 4, 0, tzinfo=UTC)
    assert first.fetched_at == NOW
    assert first.url == "https://example.com/news/1001"
    assert first.raw == {"id": "1001"}
    assert second.id == build_message_id(
        "cls",
        None,
        published_at=datetime(2026, 12, 25, 4, 10, tzinfo=UTC),
        title="另一条快讯",
        content="正文内容",
    )
    assert second.url is None
    assert second.raw is None


def test_source_error_propagates():
    source = FakeSource(error=SourceError("上游超时"))
    with pytest.raises(SourceError, match="上游超时"):
        source.fetch_messages(now=NOW)


def test_empty_fetch_returns_empty_list():
    assert FakeSource(items=[]).fetch_messages(now=NOW) == []


@pytest.mark.parametrize("title", ["", "  ", None])
def test_empty_title_is_skipped_and_logged(caplog, title):
    bad = good_item(source_id="bad", title=title, content="有正文但无标题")
    valid = good_item(source_id="ok")
    with caplog.at_level(logging.WARNING, logger="src.sources.base"):
        msgs = FakeSource(items=[bad, valid]).fetch_messages(now=NOW)
    assert len(msgs) == 1
    assert msgs[0].id == build_message_id("cls", "ok")
    assert "跳过无法归一化的消息" in caplog.text
    assert "标题为空" in caplog.text
    assert "source=cls" in caplog.text


def test_invalid_source_declaration_raises():
    class BadSource(FakeSource):
        source = "unknown"

    with pytest.raises(ValueError):
        BadSource(CONFIG)
