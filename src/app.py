"""装配与调度：定时拉取 -> 规则分析 -> 去重落盘 -> 刷新界面。

采集在后台线程执行，结果放入线程安全队列，由 GUI 主线程经 after 轮询取回
后刷新界面——后台线程不触碰任何 Tk 控件（tkinter 禁止跨线程调用），
网络请求因此不会阻塞主线程，点击不再卡顿。

公开接口：NewsView、AppRuntime、SOURCE_CLASSES、Controller、create_runtime、main
"""

from __future__ import annotations

import logging
import queue
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol

from src.analysis.lexicon import Lexicon, load_lexicon
from src.analysis.rule_engine import analyze
from src.core.config import AppConfig, load_config
from src.core.models import Row, SourceKind
from src.sources.base import BaseSource, SourceError
from src.sources.cls import ClsSource
from src.sources.eastmoney import EastmoneySource
from src.sources.official import OfficialSource
from src.storage.sqlite_store import SqliteStore

__all__ = [
    "NewsView",
    "AppRuntime",
    "SOURCE_CLASSES",
    "Controller",
    "create_runtime",
    "main",
]

logger = logging.getLogger(__name__)
_BEIJING = timezone(timedelta(hours=8), name="Asia/Shanghai")
_STARTUP_LIMIT = 200
_PUMP_MS = 50


def _run_in_background(fn: Callable[[], None]) -> object:
    """在后台守护线程执行任务，返回线程对象。"""
    thread = threading.Thread(target=fn, daemon=True, name="news-fetch")
    thread.start()
    return thread

SOURCE_CLASSES: dict[SourceKind, type[BaseSource]] = {
    "cls": ClsSource,
    "eastmoney": EastmoneySource,
    "official": OfficialSource,
}


class NewsView(Protocol):
    """展示层最小契约，便于测试注入FakeView。"""

    def set_rows(self, rows: Sequence[Row]) -> None: ...
    def append_rows(self, rows: Sequence[Row]) -> None: ...
    def set_status(self, text: str) -> None: ...
    def after(self, ms: int, callback) -> object: ...
    def after_cancel(self, after_id: object) -> None: ...
    def run(self) -> None: ...


@dataclass(frozen=True)
class AppRuntime:
    config: AppConfig
    lexicon: Lexicon
    store: SqliteStore
    view: NewsView
    sources: tuple[BaseSource, ...]
    interval_ms: int


class Controller:
    """调度器：采集在后台线程执行，结果经队列回到 GUI 主线程刷新，不阻塞界面。

    `executor` 为测试注入点：默认用后台线程；测试注入同步实现即可保持
    同步链路（`_start_round` 会立即消费已就绪的结果，无需轮询）。
    """

    def __init__(
        self,
        runtime: AppRuntime,
        *,
        executor: Callable[[Callable[[], None]], object] | None = None,
    ) -> None:
        self._runtime = runtime
        self._running = True
        self._refreshing = False
        self._after_id: object | None = None
        self._pump_id: object | None = None
        self._executor = executor or _run_in_background
        self._queue: queue.SimpleQueue = queue.SimpleQueue()

    def stop(self) -> None:
        self._running = False
        self._cancel_schedule()
        if self._pump_id is not None:
            self._runtime.view.after_cancel(self._pump_id)
            self._pump_id = None

    def _cancel_schedule(self) -> None:
        if self._after_id is not None:
            self._runtime.view.after_cancel(self._after_id)
            self._after_id = None

    def _schedule_next(self) -> None:
        if self._running and self._after_id is None:
            self._after_id = self._runtime.view.after(self._runtime.interval_ms, self.tick)

    def _schedule_pump(self) -> None:
        """主线程安排轮询队列，直到后台一轮结果就绪。"""
        if self._running and self._pump_id is None:
            self._pump_id = self._runtime.view.after(_PUMP_MS, self._drain)

    def load_initial_rows(self) -> None:
        self._runtime.store.dedupe_stored_titles()
        rows = [
            Row(msg, analyze(msg, self._runtime.lexicon))
            for msg in self._runtime.store.list_recent(limit=_STARTUP_LIMIT)
        ]
        self._runtime.view.set_rows(rows)
        logger.info("已加载历史消息: %d", len(rows))

    def _start_round(self, label: str) -> None:
        """启动一轮后台采集；执行期间 `_refreshing` 置位防重入。"""
        self._refreshing = True
        self._executor(lambda: self._collect(label))
        if self._try_drain_now():
            return
        self._schedule_pump()

    def _collect(self, label: str) -> None:
        """后台线程执行：采集、过滤、入库、分析与过期清理；不触碰界面。"""
        batches: list[list[Row]] = []
        added = 0
        errors: list[str] = []
        for source in self._runtime.sources:
            try:
                messages = source.fetch_messages()
                kept = self._runtime.store.filter_new_by_title(messages)
                added += self._runtime.store.save_new(kept)
                rows = [Row(msg, analyze(msg, self._runtime.lexicon)) for msg in kept]
                if rows:
                    batches.append(rows)
            except SourceError as exc:
                logger.warning("消息源失败: %s: %s", source.source, exc)
                errors.append(f"{source.source}: {exc}")
            except Exception:
                logger.exception("消息源未预期异常: %s", source.source)
                errors.append(f"{source.source}: 未预期异常")

        deleted = self._runtime.store.purge_expired()
        if deleted:
            logger.info("过期消息清理完成: 删除=%d", deleted)

        self._queue.put((label, batches, added, errors))

    def _try_drain_now(self) -> bool:
        """非阻塞取回结果；就绪则立即在主线程应用，返回是否取到。"""
        try:
            label, batches, added, errors = self._queue.get_nowait()
        except queue.Empty:
            return False
        self._apply(label, batches, added, errors)
        return True

    def _drain(self) -> None:
        """GUI 主线程轮询回调：结果就绪则应用，否则继续等待。"""
        self._pump_id = None
        if not self._try_drain_now():
            self._schedule_pump()

    def _apply(
        self, label: str, batches: Sequence[Sequence[Row]], added: int, errors: Sequence[str]
    ) -> None:
        """GUI 主线程执行：刷新界面并重新排程。"""
        if self._running:
            for rows in batches:
                self._runtime.view.append_rows(list(rows))

            stamp = datetime.now(_BEIJING).strftime("%H:%M:%S")
            status = f"{label}(北京) {stamp}｜新增 {added}｜源异常 {len(errors)}"
            if errors:
                status += "｜" + "；".join(errors[:2])
            self._runtime.view.set_status(status)
            self._schedule_next()
        # 复位放在最后：同步链路下 set_status 若触发重入 refresh，仍会被防重入拦截。
        self._refreshing = False

    def tick(self) -> None:
        """Tk after 驱动的自动轮询：启动后台一轮，完成后重新排程。"""
        if not self._running:
            return
        self._after_id = None
        if self._refreshing:
            # 上一轮仍在后台执行：跳过本轮，保持排程链不断。
            self._schedule_next()
            return
        self._start_round("最近轮询")

    def refresh(self) -> None:
        """手动刷新：取消待执行排程、立即启动后台一轮并重置计时。"""
        if not self._running:
            return
        if self._refreshing:
            self._runtime.view.set_status("正在采集，请稍候...")
            return
        self._cancel_schedule()
        self._start_round("手动刷新")

    def start(self) -> None:
        self.load_initial_rows()
        self.tick()
        self._runtime.view.run()


def build_sources(config: AppConfig) -> tuple[BaseSource, ...]:
    """按配置启用的源装配适配器；未实现的启用源记警告后跳过。"""
    sources: list[BaseSource] = []
    for name, source_cfg in config.sources.items():
        if not source_cfg.enabled:
            continue
        adapter = SOURCE_CLASSES.get(name)
        if adapter is None:
            logger.warning("消息源已启用但尚无适配器实现，已跳过: %s", name)
            continue
        sources.append(adapter(source_cfg))
    return tuple(sources)


def create_runtime(config: AppConfig | None = None) -> tuple[AppRuntime, Controller]:
    """装配完整运行环境，返回 runtime 与 controller。"""
    cfg = config or load_config()
    lexicon = load_lexicon(cfg.analysis)
    store = SqliteStore(cfg.storage)
    sources = build_sources(cfg)
    from src.ui.tk_app import NewsApp  # 延迟导入，使调度逻辑可在无 tkinter 环境测试

    holder: list[Controller] = []
    view = NewsApp(
        on_close=lambda: holder[0].stop() if holder else None,
        on_refresh=lambda: holder[0].refresh() if holder else None,
    )
    runtime = AppRuntime(
        config=cfg,
        lexicon=lexicon,
        store=store,
        view=view,
        sources=sources,
        interval_ms=cfg.poll_interval_seconds * 1000,
    )
    holder.append(Controller(runtime))
    return runtime, holder[0]


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    _runtime, controller = create_runtime()
    controller.start()


if __name__ == "__main__":
    main()
