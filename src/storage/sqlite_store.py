"""SQLite 消息持久化与按 ID 去重。

公开接口：SqliteStore
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta, timezone

from src.core.config import StorageConfig
from src.core.models import Message, SourceKind

__all__ = ["SqliteStore"]

logger = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL,
    published_at TEXT NOT NULL,
    fetched_at TEXT NOT NULL,
    url TEXT,
    raw TEXT
);
CREATE INDEX IF NOT EXISTS idx_messages_published_at ON messages(published_at);
CREATE INDEX IF NOT EXISTS idx_messages_fetched_at ON messages(fetched_at);
"""


def _to_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _from_iso(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(timezone.utc)


_INSERT_SQL = """
INSERT OR IGNORE INTO messages
(id, source, title, content, published_at, fetched_at, url, raw)
VALUES (?, ?, ?, ?, ?, ?, ?, ?)
"""


def _select_unique_by_title(messages: Sequence[Message]) -> dict[str, Message]:
    """同批内按标题去重，优先保留带链接者；链接情况相同时保留先出现者。"""
    chosen: dict[str, Message] = {}
    for msg in messages:
        key = msg.title.strip()
        current = chosen.get(key)
        if current is None or (msg.url and not current.url):
            chosen[key] = msg
    return chosen


class SqliteStore:
    """线程安全的消息存储；按 Message.id 去重，保留 raw 供审计。

    采集在后台线程执行、界面在主线程刷新，两者共用同一连接：
    `check_same_thread=False` 允许跨线程使用，`threading.Lock` 串行化所有操作。
    """

    def __init__(self, config: StorageConfig) -> None:
        config.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(str(config.db_path), check_same_thread=False)
        self._retention_days = config.retention_days
        with self._conn:
            self._conn.executescript(_SCHEMA)
        logger.info("SQLite 存储已就绪: %s", config.db_path)

    def __enter__(self) -> SqliteStore:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def _existing_by_title(self) -> dict[str, tuple[str, str | None]]:
        """读取库内标题 -> (id, url)，用于跨批标题去重与链接优先判定。"""
        rows = self._conn.execute("SELECT id, title, url FROM messages").fetchall()
        return {(title or "").strip(): (msg_id, url) for msg_id, title, url in rows}

    def _resolve_writes(self, messages: Iterable[Message]) -> tuple[list[str], list[Message]]:
        """返回需删除的旧记录 id 与需写入的消息（标题唯一、带链接优先）。"""
        incoming = list(messages)
        chosen = _select_unique_by_title(incoming)
        existing = self._existing_by_title()
        to_delete: list[str] = []
        to_insert: list[Message] = []
        for key, msg in chosen.items():
            old = existing.get(key)
            if old is None:
                to_insert.append(msg)
            elif old[1] is None and msg.url:
                to_delete.append(old[0])
                to_insert.append(msg)
        return to_delete, to_insert

    def filter_new_by_title(self, messages: Iterable[Message]) -> list[Message]:
        """按标题过滤出本轮需入库或替换的消息；库中已有同标题且不需替换时跳过。"""
        return self._resolve_writes(messages)[1]

    def save_new(self, messages: Iterable[Message]) -> int:
        """按 id 与标题去重写入，同标题优先保留带链接者，返回实际写入条数。"""
        incoming = list(messages)
        with self._lock:
            to_delete, to_insert = self._resolve_writes(incoming)
            rows = [
                (
                    msg.id,
                    msg.source,
                    msg.title,
                    msg.content,
                    _to_iso(msg.published_at),
                    _to_iso(msg.fetched_at),
                    msg.url,
                    json.dumps(msg.raw, ensure_ascii=False) if msg.raw is not None else None,
                )
                for msg in to_insert
            ]
            with self._conn:
                if to_delete:
                    self._conn.executemany(
                        "DELETE FROM messages WHERE id = ?", [(old_id,) for old_id in to_delete]
                    )
                cursor = self._conn.executemany(_INSERT_SQL, rows)
                added = cursor.rowcount if cursor.rowcount >= 0 else 0
        logger.info(
            "消息入库完成: 提交=%d, 新增=%d, 重复跳过=%d, 标题去重替换=%d",
            len(incoming), added, len(incoming) - added, len(to_delete),
        )
        return added

    def dedupe_stored_titles(self) -> int:
        """清理库内历史重复标题：优先保留带链接者，否则保留最早抓取的一条。"""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, title, url FROM messages ORDER BY fetched_at ASC, id ASC"
            ).fetchall()
            chosen: dict[str, tuple[str, str | None]] = {}
            to_delete: list[str] = []
            for msg_id, title, url in rows:
                key = (title or "").strip()
                current = chosen.get(key)
                if current is None:
                    chosen[key] = (msg_id, url)
                elif url and not current[1]:
                    to_delete.append(current[0])
                    chosen[key] = (msg_id, url)
                else:
                    to_delete.append(msg_id)
            if to_delete:
                with self._conn:
                    self._conn.executemany(
                        "DELETE FROM messages WHERE id = ?", [(old_id,) for old_id in to_delete]
                    )
        logger.info("历史标题去重完成: 删除=%d", len(to_delete))
        return len(to_delete)

    def list_recent(
        self, *, limit: int = 50, source: SourceKind | None = None
    ) -> list[Message]:
        """按发布时间降序返回最近消息。"""
        with self._lock:
            if source is None:
                rows = self._conn.execute(
                    "SELECT * FROM messages ORDER BY published_at DESC, id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM messages WHERE source = ? ORDER BY published_at DESC, id DESC LIMIT ?",
                    (source, limit),
                ).fetchall()
        return [self._row_to_message(row) for row in rows]

    def purge_expired(self, *, now: datetime | None = None) -> int:
        """删除 fetched_at 早于保留期的记录，返回删除条数。"""
        threshold = _to_iso((now or datetime.now(timezone.utc)) - timedelta(days=self._retention_days))
        with self._lock, self._conn:
            cursor = self._conn.execute("DELETE FROM messages WHERE fetched_at < ?", (threshold,))
            deleted = cursor.rowcount if cursor.rowcount >= 0 else 0
        logger.info("过期消息清理完成: 阈值=%s, 删除=%d", threshold, deleted)
        return deleted

    @staticmethod
    def _row_to_message(row: tuple) -> Message:
        return Message(
            id=row[0],
            source=row[1],
            title=row[2],
            content=row[3],
            published_at=_from_iso(row[4]),
            fetched_at=_from_iso(row[5]),
            url=row[6],
            raw=json.loads(row[7]) if row[7] is not None else None,
        )
