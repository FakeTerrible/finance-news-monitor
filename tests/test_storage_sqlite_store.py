import logging
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from src.core.config import StorageConfig
from src.core.models import Message
from src.storage.sqlite_store import SqliteStore, _to_iso

UTC = timezone.utc
NOW = datetime(2026, 12, 25, 5, 0, tzinfo=UTC)


def make_message(msg_id="m1", *, source="eastmoney", hours_ago=0, fetched_at=NOW, url=None, title=None, raw=None):
    published = NOW - timedelta(hours=hours_ago)
    return Message(
        id=msg_id,
        source=source,
        title=title if title is not None else f"标题 {msg_id}",
        content=f"正文 {msg_id}",
        published_at=published,
        fetched_at=fetched_at,
        url=url,
        raw=raw,
    )


@pytest.fixture
def store(tmp_path):
    cfg = StorageConfig(db_path=tmp_path / "data/news.db", retention_days=30)
    with SqliteStore(cfg) as instance:
        yield instance


def test_save_new_and_roundtrip(store):
    msgs = [make_message("m1", raw={"中文": "测试"}), make_message("m2")]
    assert store.save_new(msgs) == 2
    recent = store.list_recent()
    assert [m.id for m in recent] == ["m2", "m1"]
    assert recent[1].raw == {"中文": "测试"}
    assert recent[0].published_at == NOW
    assert recent[0].fetched_at.tzinfo is UTC


def test_deduplication_by_id(store, caplog):
    msgs = [make_message("m1"), make_message("m2")]
    assert store.save_new(msgs) == 2
    with caplog.at_level(logging.INFO, logger="src.storage.sqlite_store"):
        assert store.save_new(msgs + [make_message("m3")]) == 1
    assert len(store.list_recent()) == 3
    assert "重复跳过=2" in caplog.text


def test_duplicate_within_single_batch(store):
    assert store.save_new([make_message("m1"), make_message("m1")]) == 1
    assert len(store.list_recent()) == 1


def test_list_recent_limit_and_source_filter(store):
    store.save_new([
        make_message("e1", source="eastmoney", hours_ago=1),
        make_message("e2", source="eastmoney", hours_ago=3),
        make_message("c1", source="cls", hours_ago=2),
    ])
    assert [m.id for m in store.list_recent(limit=2)] == ["e1", "c1"]
    assert [m.id for m in store.list_recent(source="eastmoney")] == ["e1", "e2"]


def test_purge_expired_uses_fetched_at(store, caplog):
    old = NOW - timedelta(days=31)
    store.save_new([
        make_message("old", fetched_at=old),
        make_message("fresh", fetched_at=NOW),
    ])
    with caplog.at_level(logging.INFO, logger="src.storage.sqlite_store"):
        assert store.purge_expired(now=NOW) == 1
    assert [m.id for m in store.list_recent()] == ["fresh"]
    assert "过期消息清理完成" in caplog.text


def test_purge_expired_three_day_boundary(tmp_path):
    cfg = StorageConfig(db_path=tmp_path / "three_days.db", retention_days=3)
    with SqliteStore(cfg) as store:
        store.save_new([
            make_message("too_old", fetched_at=NOW - timedelta(days=3, seconds=1)),
            make_message("within", fetched_at=NOW - timedelta(days=2, hours=23)),
        ])
        assert store.purge_expired(now=NOW) == 1
        assert [m.id for m in store.list_recent()] == ["within"]


def test_same_title_in_batch_prefers_url(store):
    no_url = make_message("no_url", source="eastmoney", title="同一标题")
    with_url = make_message("with_url", source="cls", title=" 同一标题 ", url="https://example.com/1")
    assert store.save_new([no_url, with_url]) == 1
    assert [m.id for m in store.list_recent()] == ["with_url"]
    assert store.list_recent()[0].url == "https://example.com/1"


def test_url_message_replaces_existing_title_without_url(store):
    store.save_new([make_message("old", source="eastmoney", title="同一标题")])
    new = make_message("new", source="cls", title="同一标题", url="https://example.com/2")
    assert store.filter_new_by_title([new]) == [new]
    assert store.save_new([new]) == 1
    assert [m.id for m in store.list_recent()] == ["new"]
    assert store.list_recent()[0].url == "https://example.com/2"


def test_existing_url_wins_over_later_duplicate(store):
    store.save_new([make_message("old", source="cls", title="同一标题", url="https://example.com/1")])
    incoming = make_message("new", source="eastmoney", title="同一标题", url="https://example.com/2")
    assert store.filter_new_by_title([incoming]) == []
    assert store.save_new([incoming]) == 0
    assert [m.id for m in store.list_recent()] == ["old"]


def test_dedupe_stored_titles_prefers_url(tmp_path):
    cfg = StorageConfig(db_path=tmp_path / "dup.db", retention_days=3)
    messages = [
        make_message("first", fetched_at=NOW - timedelta(hours=3), title="重复标题"),
        make_message("second", fetched_at=NOW - timedelta(hours=2), title="重复标题"),
        make_message("third", fetched_at=NOW - timedelta(hours=1), title="重复标题", url="https://example.com/3"),
        make_message("other", title="其他标题"),
    ]
    # 用原始 SQL 模拟历史遗留的同标题记录（绕过 save_new 的标题去重）
    with SqliteStore(cfg):
        pass
    conn = sqlite3.connect(str(cfg.db_path))
    with conn:
        conn.executemany(
            "INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [
                (m.id, m.source, m.title, m.content, _to_iso(m.published_at), _to_iso(m.fetched_at), m.url, None)
                for m in messages
            ],
        )
    conn.close()
    with SqliteStore(cfg) as store:
        assert store.dedupe_stored_titles() == 2
        assert [m.id for m in store.list_recent()] == ["third", "other"]
        assert store.dedupe_stored_titles() == 0


def test_close_is_idempotent(tmp_path):
    store = SqliteStore(StorageConfig(db_path=tmp_path / "x.db", retention_days=30))
    store.close()
    store.close()
