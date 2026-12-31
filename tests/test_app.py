import logging
import threading
import time
from datetime import datetime, timezone

from src.app import SOURCE_CLASSES, AppRuntime, Controller, build_sources
from src.analysis.lexicon import Lexicon, StockRef, TermRule
from src.core.config import AnalysisConfig, AppConfig, SourceConfig, StorageConfig
from src.core.models import Message, build_message_id
from src.sources.base import BaseSource, RawItem, SourceError

UTC = timezone.utc
NOW = datetime(2026, 12, 25, 5, 0, tzinfo=UTC)


class FakeSource(BaseSource):
    source = "eastmoney"

    def __init__(self, config, items=None, error=None):
        super().__init__(config)
        self._items = items if items is not None else []
        self._error = error
        self.calls = 0

    def fetch(self) -> list[RawItem]:
        self.calls += 1
        if self._error is not None:
            raise self._error
        return self._items


class FakeView:
    def __init__(self):
        self.rows = []
        self.appended = []
        self.status = ""
        self.scheduled = []
        self.cancelled = []
        self.ran = False

    def set_rows(self, rows):
        self.rows = list(rows)

    def append_rows(self, rows):
        self.appended.append(list(rows))

    def set_status(self, text):
        self.status = text

    def after(self, ms, callback):
        self.scheduled.append((ms, callback))
        return len(self.scheduled)

    def after_cancel(self, after_id):
        self.cancelled.append(after_id)

    def run(self):
        self.ran = True


def make_controller(runtime):
    """同步注入 executor：测试链路保持同步，结果就绪即被消费，无需轮询。"""
    return Controller(runtime, executor=lambda fn: fn())


def make_lexicon():
    return Lexicon(
        version="1.0.0",
        bullish=(TermRule("中标", 0.8),),
        bearish=(TermRule("处罚", 0.9),),
        negations=("未",),
        sector_keywords={"半导体": ("芯片",)},
        stocks=(StockRef("688981", "中芯国际", ("半导体",)),),
    )


def make_config(tmp_path, *, enabled=True):
    return AppConfig(
        poll_interval_seconds=30,
        sources={
            "cls": SourceConfig(enabled=False, endpoint=""),
            "eastmoney": SourceConfig(enabled=enabled, endpoint="https://example.com/feed"),
            "official": SourceConfig(enabled=False, endpoint=""),
        },
        storage=StorageConfig(db_path=tmp_path / "news.db", retention_days=30),
        analysis=AnalysisConfig(
            lexicon_path=tmp_path / "x.json",
            mapping_path=tmp_path / "y.json",
            rule_version="1.0.0",
        ),
    )


def make_runtime(tmp_path, source, view, config=None):
    cfg = config or make_config(tmp_path)
    from src.storage.sqlite_store import SqliteStore

    return AppRuntime(
        config=cfg,
        lexicon=make_lexicon(),
        store=SqliteStore(cfg.storage),
        view=view,
        sources=(source,),
        interval_ms=cfg.poll_interval_seconds * 1000,
    )


def test_tick_collects_analyzes_persists_and_deduplicates(tmp_path):
    item = RawItem(
        source_id="1001",
        title="芯片企业中标",
        content="金额可观",
        published_at=datetime(2026, 12, 25, 12, 0),
        url=None,
        raw={"code": "1001"},
    )
    source = FakeSource(make_config(tmp_path).sources["eastmoney"], items=[item])
    view = FakeView()
    runtime = make_runtime(tmp_path, source, view)
    controller = make_controller(runtime)
    try:
        controller.tick()
        assert len(view.appended) == 1
        row = view.appended[0][0]
        assert row.analysis.sentiment == "bullish"
        assert row.analysis.hits[0].code == "688981"
        assert "新增 1" in view.status
        assert view.scheduled[0][0] == 30000

        controller.tick()
        assert source.calls == 2
        assert "新增 0" in view.status
        assert len(runtime.store.list_recent()) == 1
    finally:
        runtime.store.close()


def test_source_error_is_logged_and_scheduling_continues(tmp_path, caplog):
    source = FakeSource(
        make_config(tmp_path).sources["eastmoney"], error=SourceError("上游超时")
    )
    view = FakeView()
    runtime = make_runtime(tmp_path, source, view)
    controller = make_controller(runtime)
    try:
        with caplog.at_level(logging.WARNING):
            controller.tick()
        assert "上游超时" in caplog.text
        assert "源异常 1" in view.status
        assert len(view.scheduled) == 1
    finally:
        runtime.store.close()


def test_stop_cancels_next_schedule(tmp_path):
    source = FakeSource(make_config(tmp_path).sources["eastmoney"], items=[])
    view = FakeView()
    runtime = make_runtime(tmp_path, source, view)
    controller = make_controller(runtime)
    try:
        controller.tick()
        controller.stop()
        controller.tick()
        assert len(view.scheduled) == 1
        assert view.cancelled == [1]
    finally:
        runtime.store.close()


def test_load_initial_rows_and_start(tmp_path):
    source = FakeSource(make_config(tmp_path).sources["eastmoney"], items=[])
    view = FakeView()
    runtime = make_runtime(tmp_path, source, view)
    controller = make_controller(runtime)
    try:
        runtime.store.save_new([
            Message(
                id="hist1",
                source="eastmoney",
                title="历史消息",
                content="正文",
                published_at=NOW,
                fetched_at=NOW,
                url=None,
            )
        ])
        controller.start()
        assert len(view.rows) == 1
        assert view.rows[0].message.id == "hist1"
        assert view.rows[0].analysis.sentiment == "neutral"
        assert view.ran is True
    finally:
        runtime.store.close()


def test_refresh_runs_immediately_and_resets_schedule(tmp_path):
    item = RawItem(
        source_id="2002",
        title="芯片企业中标",
        content="金额可观",
        published_at=datetime(2026, 12, 25, 12, 0),
        url=None,
        raw={"code": "2002"},
    )
    source = FakeSource(make_config(tmp_path).sources["eastmoney"], items=[item])
    view = FakeView()
    runtime = make_runtime(tmp_path, source, view)
    controller = make_controller(runtime)
    try:
        controller.tick()
        assert len(view.scheduled) == 1

        controller.refresh()
        assert source.calls == 2
        assert view.cancelled == [1]
        assert len(view.scheduled) == 2
        assert view.scheduled[1][0] == 30000
        assert "手动刷新" in view.status
        assert "新增 0" in view.status
    finally:
        runtime.store.close()


class ReentrantView(FakeView):
    def __init__(self):
        super().__init__()
        self.controller = None
        self.reentry = 0

    def set_status(self, text):
        super().set_status(text)
        if self.controller is not None and "手动刷新" in text and self.reentry == 0:
            self.reentry += 1
            self.controller.refresh()


def test_refresh_prevents_reentry_and_ignores_stop(tmp_path):
    source = FakeSource(make_config(tmp_path).sources["eastmoney"], items=[])
    view = ReentrantView()
    runtime = make_runtime(tmp_path, source, view)
    controller = make_controller(runtime)
    view.controller = controller
    try:
        controller.refresh()
        assert view.reentry == 1
        assert source.calls == 1
        assert len(view.scheduled) == 1

        controller.stop()
        controller.refresh()
        assert source.calls == 1
        assert len(view.scheduled) == 1
    finally:
        runtime.store.close()


def test_tick_dedupes_by_title_preferring_url(tmp_path):
    plain = RawItem(
        source_id="1",
        title="同一标题",
        content="快讯A",
        published_at=datetime(2026, 12, 25, 12, 0),
        url=None,
        raw={"id": "1"},
    )
    linked = RawItem(
        source_id="2",
        title="同一标题",
        content="快讯B",
        published_at=datetime(2026, 12, 25, 12, 1),
        url="https://example.com/2",
        raw={"id": "2"},
    )
    source = FakeSource(
        make_config(tmp_path).sources["eastmoney"], items=[plain, linked]
    )
    view = FakeView()
    runtime = make_runtime(tmp_path, source, view)
    controller = make_controller(runtime)
    try:
        controller.tick()
        assert "新增 1" in view.status
        assert [r.message.id for r in view.appended[0]] == [
            build_message_id("eastmoney", "2")
        ]
        stored = runtime.store.list_recent()
        assert len(stored) == 1
        assert stored[0].url == "https://example.com/2"
    finally:
        runtime.store.close()


def test_build_sources_assembles_all_enabled_and_warns_unimplemented(tmp_path, caplog, monkeypatch):
    cfg = make_config(tmp_path)
    cfg.sources["cls"] = SourceConfig(enabled=True, endpoint="https://example.com/cls")
    cfg.sources["official"] = SourceConfig(enabled=True, endpoint="https://example.com/official")
    assert [s.source for s in build_sources(cfg)] == ["cls", "eastmoney", "official"]

    monkeypatch.delitem(SOURCE_CLASSES, "official")
    with caplog.at_level(logging.WARNING):
        sources = build_sources(cfg)
    assert [s.source for s in sources] == ["cls", "eastmoney"]
    assert "official" in caplog.text
    assert "尚无适配器实现" in caplog.text


def test_round_runs_in_worker_thread_and_drains_on_main(tmp_path):
    """默认 executor 使用后台线程；结果经队列由主线程轮询回调取回再刷新。"""
    item = RawItem(
        source_id="3003",
        title="芯片企业中标",
        content="金额可观",
        published_at=datetime(2026, 12, 25, 12, 0),
        url=None,
        raw={"code": "3003"},
    )
    fetch_threads: list[str] = []

    class ThreadRecordingSource(FakeSource):
        def fetch(self):
            fetch_threads.append(threading.current_thread().name)
            return super().fetch()

    source = ThreadRecordingSource(make_config(tmp_path).sources["eastmoney"], items=[item])
    view = FakeView()
    runtime = make_runtime(tmp_path, source, view)
    controller = Controller(runtime)  # 默认：后台线程 + 队列轮询
    try:
        controller.tick()
        deadline = time.monotonic() + 5.0
        while time.monotonic() < deadline:
            if view.scheduled:
                ms, callback = view.scheduled[0]
                if ms == 50:
                    view.scheduled.pop(0)
                    callback()  # 模拟主线程事件循环执行轮询回调
            if "新增" in view.status:
                break
            time.sleep(0.01)
        assert "新增 1" in view.status
        assert any(name != "MainThread" for name in fetch_threads)
        assert view.scheduled and view.scheduled[0][0] == 30000  # 完成后重新排程
    finally:
        controller.stop()
        runtime.store.close()


def test_refresh_is_ignored_while_round_in_progress(tmp_path):
    """上一轮仍在执行时手动刷新被忽略并提示，不叠加采集。"""
    pending: list = []
    source = FakeSource(make_config(tmp_path).sources["eastmoney"], items=[])
    view = FakeView()
    runtime = make_runtime(tmp_path, source, view)
    controller = Controller(runtime, executor=pending.append)
    try:
        controller.refresh()
        assert len(pending) == 1
        assert view.scheduled and view.scheduled[0][0] == 50  # 队列轮询已安排

        controller.refresh()  # 后台轮未完成：被忽略
        assert len(pending) == 1
        assert view.status == "正在采集，请稍候..."

        pending[0]()  # 完成挂起的一轮采集，结果进入队列
        view.scheduled[0][1]()  # 主线程轮询回调取回结果并应用
        assert "手动刷新" in view.status
        assert view.scheduled[1][0] == 30000
    finally:
        controller.stop()
        runtime.store.close()


def test_apply_after_stop_does_not_touch_view(tmp_path):
    """停止后完成的后台轮不刷新界面、不排程，仅复位状态。"""
    pending: list = []
    source = FakeSource(make_config(tmp_path).sources["eastmoney"], items=[])
    view = FakeView()
    runtime = make_runtime(tmp_path, source, view)
    controller = Controller(runtime, executor=pending.append)
    try:
        controller.refresh()
        pump_callback = view.scheduled[0][1]
        controller.stop()
        pending[0]()  # stop 之后才完成采集
        pump_callback()  # 主线程轮询回调取回结果
        assert view.status == ""
        assert view.appended == []
        # stop 已取消轮询与排程：队列有结果也不再续排
        assert view.scheduled[1:] == []
    finally:
        runtime.store.close()
