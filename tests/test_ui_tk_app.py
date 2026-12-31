import time
from datetime import datetime, timedelta, timezone

import pytest

from src.core.models import AnalysisResult, DISCLAIMER, Message, StockImpact
from src.ui.tk_app import (
    THEMES,
    Row,
    format_sentiment,
    sentiment_color,
    sort_rows,
    summarize_hits,
)

UTC = timezone.utc
NOW = datetime(2026, 12, 25, 5, 0, tzinfo=UTC)


def make_message(msg_id, hours_ago=0, url=None, title=None):
    return Message(
        id=msg_id,
        source="eastmoney",
        title=title if title is not None else f"标题 {msg_id}",
        content="正文",
        published_at=NOW - timedelta(hours=hours_ago),
        fetched_at=NOW,
        url=url,
    )


def test_format_sentiment_and_color():
    assert format_sentiment("bullish") == "利好"
    assert format_sentiment("bearish") == "利空"
    assert format_sentiment("neutral") == "中性"
    assert format_sentiment(None) == "—"
    assert sentiment_color("bullish") == "#c62828"
    assert sentiment_color("bearish") == "#2e7d32"
    assert sentiment_color("neutral") == "#616161"


def test_summarize_hits():
    impact = StockImpact("600519", "贵州茅台", "bullish", ("中标",), "依据", 0.9)
    result = AnalysisResult(
        message_id="m1",
        sentiment="bullish",
        hits=(impact,),
        matched_terms=("中标",),
        reason="命中利好词",
        rule_version="1.0.0",
        disclaimer=DISCLAIMER,
        analyzed_at=NOW,
    )
    assert summarize_hits(None) == "—"
    assert summarize_hits(result) == "600519 贵州茅台"
    assert summarize_hits(AnalysisResult(
        message_id="m2", sentiment="neutral", hits=(), matched_terms=(),
        reason="无", rule_version="1.0.0", disclaimer=DISCLAIMER, analyzed_at=NOW,
    )) == "未匹配到个股"


def test_sort_rows_orders_and_deduplicates():
    rows = [
        Row(make_message("old", hours_ago=3)),
        Row(make_message("new", hours_ago=1)),
        Row(make_message("old", hours_ago=3)),
        Row(make_message("mid", hours_ago=2)),
    ]
    assert [r.message.id for r in sort_rows(rows)] == ["new", "mid", "old"]


def test_sort_rows_dedupes_by_title_preferring_url():
    rows = [
        Row(make_message("no_url", hours_ago=1, title="同一标题")),
        Row(make_message("with_url", hours_ago=3, title=" 同一标题 ", url="https://example.com/1")),
        Row(make_message("other", hours_ago=2)),
    ]
    assert [r.message.id for r in sort_rows(rows)] == ["other", "with_url"]


def test_gui_smoke_if_display_available():
    tkinter = pytest.importorskip("tkinter")
    try:
        from src.ui.tk_app import NewsApp

        app = NewsApp()
    except tkinter.TclError:
        pytest.skip("当前环境无图形显示")
    app.set_rows([Row(make_message("m1"))])
    app.set_status("测试状态")
    app.update_idletasks()
    assert app._tree.exists("m1")
    assert "测试状态" in app._status.cget("text")
    app.destroy()


def test_refresh_button_triggers_callback_and_prevents_double_click():
    tkinter = pytest.importorskip("tkinter")
    calls = []
    try:
        from src.ui.tk_app import NewsApp

        app = NewsApp(on_refresh=lambda: calls.append("refreshed"))
    except tkinter.TclError:
        pytest.skip("当前环境无图形显示")
    try:
        assert app._refresh_button.cget("text") == "刷新"
        app._refresh_button.invoke()
        assert str(app._refresh_button.cget("state")) == "disabled"
        assert "正在刷新" in app._status.cget("text")
        app._refresh_button.invoke()  # 禁用期间重复点击应被忽略
        deadline = time.monotonic() + 2.0
        while not calls and time.monotonic() < deadline:
            app.update()
        assert calls == ["refreshed"]
        assert str(app._refresh_button.cget("state")) == "normal"
    finally:
        app.destroy()


def test_ui_fonts_are_enlarged():
    tkinter = pytest.importorskip("tkinter")
    try:
        from tkinter import ttk

        from src.ui.tk_app import NewsApp

        app = NewsApp()
    except tkinter.TclError:
        pytest.skip("当前环境无图形显示")
    try:
        style = ttk.Style(app)

        def size(value):
            return int(str(value).rstrip(")}").split()[-1])

        assert size(style.lookup("Treeview", "font")) >= 11
        assert size(style.lookup("Treeview.Heading", "font")) >= 11
        assert size(style.lookup("App.TButton", "font")) >= 11
        assert size(style.lookup("Status.TLabel", "font")) >= 11
        assert size(style.lookup("Disclaimer.TLabel", "font")) >= 10
        assert size(app._detail.cget("font")) >= 11
        assert int(style.lookup("Treeview", "rowheight")) >= 26

        def effective_size(widget):
            opts = set(widget.keys()) if hasattr(widget, "keys") else set()
            if "style" in opts and widget.cget("style"):
                font_val = style.lookup(widget.cget("style"), "font")
                if font_val:
                    return size(font_val)
            if "font" in opts and widget.cget("font"):
                return size(widget.cget("font"))
            font_val = style.lookup(widget.winfo_class(), "font")
            return size(font_val) if font_val else None

        def walk(widget):
            opts = set(widget.keys()) if hasattr(widget, "keys") else set()
            text = str(widget.cget("text")) if "text" in opts else ""
            if text or widget.winfo_class() in ("Treeview", "Text"):
                got = effective_size(widget)
                assert got is not None
                assert got == (10 if DISCLAIMER in text else 11), (
                    f"{widget.winfo_class()} 字号不一致: {got}"
                )
            for child in widget.winfo_children():
                walk(child)

        walk(app)
    finally:
        app.destroy()


def test_refresh_button_without_callback_is_noop():
    tkinter = pytest.importorskip("tkinter")
    try:
        from src.ui.tk_app import NewsApp

        app = NewsApp()
    except tkinter.TclError:
        pytest.skip("当前环境无图形显示")
    try:
        app._refresh_button.invoke()
        assert str(app._refresh_button.cget("state")) == "normal"
    finally:
        app.destroy()


def _luminance(color):
    r, g, b = (int(color[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def test_themes_contrast_and_required_colors():
    assert set(THEMES) == {"light", "dark"}
    assert set(THEMES["light"]) == set(THEMES["dark"])
    assert {"bg", "fg", "surface", "muted", "bullish", "bearish", "neutral"} <= set(THEMES["dark"])
    assert _luminance(THEMES["dark"]["bg"]) < _luminance(THEMES["light"]["bg"])
    for name, colors in THEMES.items():
        contrast = _luminance(colors["fg"]) - _luminance(colors["surface"])
        assert contrast > 0.3 if name == "dark" else contrast < -0.3, name
        assert colors["bullish"] != colors["bearish"] != colors["neutral"]


def test_default_light_theme_and_toggle():
    tkinter = pytest.importorskip("tkinter")
    try:
        from tkinter import ttk

        from src.ui.tk_app import NewsApp

        app = NewsApp()
    except tkinter.TclError:
        pytest.skip("当前环境无图形显示")
    try:
        style = ttk.Style(app)
        assert app._theme == "light"
        assert app._theme_button.cget("text") == ""
        assert app._theme_button.cget("image")[0] == app._icon_moon.name
        assert app._detail.cget("bg") == THEMES["light"]["surface"]
        assert app._detail.cget("fg") == THEMES["light"]["fg"]
        assert style.lookup("Treeview", "background") == THEMES["light"]["surface"]
        assert str(app._tree.tag_configure("bullish", "foreground")) == THEMES["light"]["bullish"]

        app._theme_button.invoke()
        assert app._theme == "dark"
        assert app._theme_button.cget("text") == ""
        assert app._theme_button.cget("image")[0] == app._icon_sun.name
        assert app._detail.cget("bg") == THEMES["dark"]["surface"]
        assert str(app._tree.tag_configure("bullish", "foreground")) == THEMES["dark"]["bullish"]

        app.set_theme("light")
        assert app._theme == "light"
        assert app._theme_button.cget("image")[0] == app._icon_moon.name
        with pytest.raises(ValueError, match="未知主题"):
            app.set_theme("invalid")
    finally:
        app.destroy()


def test_native_window_controls_restored():
    tkinter = pytest.importorskip("tkinter")
    try:
        from src.ui.tk_app import NewsApp

        app = NewsApp()
    except tkinter.TclError:
        pytest.skip("当前环境无图形显示")
    try:
        assert "国内财经消息监控" in app.title()
        assert not hasattr(app, "_traffic")
        assert not hasattr(app, "_titlebar")
        assert app.protocol("WM_DELETE_WINDOW")
        for colors in THEMES.values():
            assert {"border", "divider", "accent"} <= set(colors)
            assert "titlebar" not in colors
    finally:
        app.destroy()


def test_macos_sash_initialized():
    tkinter = pytest.importorskip("tkinter")
    try:
        from src.ui.tk_app import NewsApp

        app = NewsApp()
    except tkinter.TclError:
        pytest.skip("当前环境无图形显示")
    try:
        app.update()
        app._init_sash()
        assert 0.55 < app._paned.sashpos(0) / app._paned.winfo_width() < 0.7
    finally:
        app.destroy()
