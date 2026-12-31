"""Tkinter 桌面展示层：只渲染，不做分析、不访问网络或存储。

公开接口：Row、SENTIMENT_LABELS、SOURCE_LABELS、THEMES、format_sentiment、
sentiment_color、summarize_hits、sort_rows、NewsApp

界面内容区风格参考 macOS：浅灰分组背景、白色卡片式列表与详情、
细分隔线与系统蓝强调色；窗口保留系统原生标题栏与控制按钮，明暗主题可切换。
"""

from __future__ import annotations

import math
import tkinter as tk
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime, timedelta, timezone
from tkinter import font as tkfont
from tkinter import ttk

from src.core.models import DISCLAIMER, Row, Sentiment, SourceKind

__all__ = [
    "Row",
    "SENTIMENT_LABELS",
    "SOURCE_LABELS",
    "THEMES",
    "format_sentiment",
    "sentiment_color",
    "summarize_hits",
    "sort_rows",
    "NewsApp",
]

SENTIMENT_LABELS: dict[Sentiment | None, str] = {
    "bullish": "利好",
    "bearish": "利空",
    "neutral": "中性",
    None: "—",
}
SOURCE_LABELS: dict[SourceKind, str] = {
    "cls": "财联社",
    "eastmoney": "东方财富",
    "official": "交易所/监管公告",
}
_BEIJING = timezone(timedelta(hours=8), name="Asia/Shanghai")
_COLORS = {"bullish": "#c62828", "bearish": "#2e7d32", "neutral": "#616161", None: "#424242"}
_TIME_FORMAT = "%Y-%m-%d %H:%M:%S"
_FONT_SIZE = 11
_SMALL_FONT_SIZE = 10
_ROW_HEIGHT = 30
_WINDOW_SIZE = "1180x720"

# 两套主题的语义色：参考 macOS 系统浅色/深色外观；情绪色在夜间提亮以保持对比度
THEMES: dict[str, dict[str, str]] = {
    "light": {
        "bg": "#f5f5f7",
        "fg": "#1d1d1f",
        "muted": "#86868b",
        "surface": "#ffffff",
        "heading_bg": "#f5f5f7",
        "select_bg": "#dceaff",
        "select_fg": "#1d1d1f",
        "button_bg": "#ffffff",
        "button_active": "#e8e8ed",
        "scroll_bg": "#c7c7cc",
        "trough": "#f5f5f7",
        "bullish": "#c62828",
        "bearish": "#2e7d32",
        "neutral": "#6e6e73",
        "border": "#d2d2d7",
        "divider": "#d2d2d7",
        "accent": "#007aff",
        "accent_active": "#0062cc",
    },
    "dark": {
        "bg": "#1e1e20",
        "fg": "#f5f5f7",
        "muted": "#98989d",
        "surface": "#2c2c2e",
        "heading_bg": "#3a3a3c",
        "select_bg": "#2c4a75",
        "select_fg": "#ffffff",
        "button_bg": "#3a3a3c",
        "button_active": "#48484a",
        "scroll_bg": "#5a5a5e",
        "trough": "#1e1e20",
        "bullish": "#ff6b6b",
        "bearish": "#66bb6a",
        "neutral": "#b0bec5",
        "border": "#3a3a3c",
        "divider": "#3a3a3c",
        "accent": "#0a84ff",
        "accent_active": "#0070e0",
    },
}


def _ui_font(size: int) -> tuple[str, int]:
    """沿用系统默认字体族，仅放大字号，避免退化成宋体。"""
    family = tkfont.nametofont("TkDefaultFont").actual()["family"]
    return (family, size)


_ICON_SIZE = 22


def _circle_points(cx: float, cy: float, radius: float):
    for y in range(_ICON_SIZE):
        for x in range(_ICON_SIZE):
            if (x - cx) ** 2 + (y - cy) ** 2 <= radius * radius:
                yield x, y


def _make_sun_icon(master: tk.Misc, color: str) -> tk.PhotoImage:
    """用透明背景绘制太阳图案，随主题前景色变化。"""
    img = tk.PhotoImage(master=master, width=_ICON_SIZE, height=_ICON_SIZE)
    cx = cy = (_ICON_SIZE - 1) / 2
    for x, y in _circle_points(cx, cy, 4.2):
        img.put(color, to=(x, y, x + 1, y + 1))
    for angle in range(0, 360, 45):
        rad = math.radians(angle)
        for step in range(6):
            dist = 6.2 + step * 0.75
            x = round(cx + dist * math.cos(rad))
            y = round(cy + dist * math.sin(rad))
            if 0 <= x < _ICON_SIZE and 0 <= y < _ICON_SIZE:
                img.put(color, to=(x, y, x + 1, y + 1))
    return img


def _make_moon_icon(master: tk.Misc, color: str) -> tk.PhotoImage:
    """用透明背景绘制月牙图案，随主题前景色变化。"""
    img = tk.PhotoImage(master=master, width=_ICON_SIZE, height=_ICON_SIZE)
    cx = cy = (_ICON_SIZE - 1) / 2
    cut_x, cut_y, cut_r = cx + 4.0, cy - 3.0, 8.5
    for x, y in _circle_points(cx, cy, 9.5):
        if (x - cut_x) ** 2 + (y - cut_y) ** 2 > cut_r * cut_r:
            img.put(color, to=(x, y, x + 1, y + 1))
    return img


def format_sentiment(sentiment: Sentiment | None) -> str:
    return SENTIMENT_LABELS.get(sentiment, "—")


def sentiment_color(sentiment: Sentiment | None) -> str:
    return _COLORS.get(sentiment, _COLORS[None])


def summarize_hits(analysis: AnalysisResult | None) -> str:
    if analysis is None:
        return "—"
    if not analysis.hits:
        return "未匹配到个股"
    return "、".join(f"{hit.code} {hit.name}" for hit in analysis.hits[:4]) + (
        " 等" if len(analysis.hits) > 4 else ""
    )


def sort_rows(rows: Iterable[Row]) -> list[Row]:
    """按发布时间降序、ID 升序排序；按 ID 与标题去重，同标题优先保留带链接者。"""
    unique: dict[str, Row] = {row.message.id: row for row in rows}
    by_title: dict[str, Row] = {}
    for row in unique.values():
        key = row.message.title.strip()
        current = by_title.get(key)
        if current is None or (row.message.url and not current.message.url):
            by_title[key] = row
    return sorted(
        by_title.values(),
        key=lambda row: (-row.message.published_at.astimezone(timezone.utc).timestamp(), row.message.id),
    )


def _fmt_time(value: datetime) -> str:
    return value.astimezone(_BEIJING).strftime(_TIME_FORMAT)


class NewsApp(tk.Tk):
    def __init__(
        self,
        *,
        on_close: Callable[[], None] | None = None,
        on_refresh: Callable[[], None] | None = None,
        theme: str = "light",
    ) -> None:
        if theme not in THEMES:
            raise ValueError(f"未知主题: {theme}")
        super().__init__()
        self.title("国内财经消息监控（本地非商业原型）")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        width, height = (int(part) for part in _WINDOW_SIZE.split("x"))
        x, y = max(0, (sw - width) // 2), max(0, (sh - height) // 2)
        initial_geometry = f"{_WINDOW_SIZE}+{x}+{y}"
        self.geometry(initial_geometry)
        self.minsize(900, 560)
        self._on_close = on_close
        self._on_refresh = on_refresh
        self._theme = theme
        self._rows: dict[str, Row] = {}
        self._build_widgets()
        self.set_theme(theme)
        self._sash_initialized = False
        self.after(50, self._init_sash)
        self.protocol("WM_DELETE_WINDOW", self._handle_close)

    def _build_widgets(self) -> None:
        self._body_font = _ui_font(_FONT_SIZE)
        self._small_font = _ui_font(_SMALL_FONT_SIZE)

        root = ttk.Frame(self, padding=12)
        root.pack(fill="both", expand=True)

        self._paned = ttk.PanedWindow(root, orient="horizontal")
        self._paned.pack(fill="both", expand=True)
        paned = self._paned

        left = ttk.Frame(paned)
        card_left = tk.Frame(left, bd=0)
        card_left.pack(fill="both", expand=True)
        columns = ("time", "source", "sentiment", "title", "hits")
        self._tree = ttk.Treeview(
            card_left, columns=columns, show="headings", selectmode="browse"
        )
        headings = {
            "time": ("发布时间(北京)", 145),
            "source": ("来源", 82),
            "sentiment": ("情绪", 52),
            "title": ("标题", 250),
            "hits": ("关联个股", 175),
        }
        for key, (text, width) in headings.items():
            self._tree.heading(key, text=text)
            self._tree.column(key, width=width, anchor="w")
        ybar = ttk.Scrollbar(card_left, orient="vertical", command=self._tree.yview)
        self._tree.configure(yscrollcommand=ybar.set)
        self._tree.pack(side="left", fill="both", expand=True, padx=(1, 0), pady=(1, 0))
        ybar.pack(side="right", fill="y")
        self._tree.bind("<<TreeviewSelect>>", self._on_select)
        self._card_left = card_left
        paned.add(left, weight=4)

        right = ttk.Frame(paned, padding=(6, 0, 0, 0))
        self._detail = tk.Text(
            right, wrap="word", state="disabled", height=20,
            font=self._body_font, relief="flat", bd=0,
            highlightthickness=1, padx=12, pady=10,
        )
        dbar = ttk.Scrollbar(right, orient="vertical", command=self._detail.yview)
        self._detail.configure(yscrollcommand=dbar.set)
        self._detail.pack(side="left", fill="both", expand=True)
        dbar.pack(side="right", fill="y")
        paned.add(right, weight=2)

        ttk.Separator(root, orient="horizontal", style="App.TSeparator").pack(
            fill="x", pady=(10, 0)
        )
        footer = ttk.Frame(root)
        footer.pack(fill="x", pady=(6, 0))
        texts = ttk.Frame(footer)
        texts.pack(side="left", fill="x", expand=True)
        self._status = ttk.Label(texts, text="就绪", anchor="w", style="Status.TLabel")
        self._status.pack(fill="x", pady=(0, 2))
        ttk.Label(
            texts, text=DISCLAIMER, anchor="w", style="Disclaimer.TLabel"
        ).pack(fill="x")
        actions = ttk.Frame(footer)
        actions.pack(side="right", padx=(12, 0))
        self._refresh_button = ttk.Button(
            actions, text="刷新", command=self._handle_refresh, width=8, style="App.TButton"
        )
        self._refresh_button.pack(side="right")
        self._theme_button = ttk.Button(
            actions, command=self.toggle_theme, style="Icon.TButton"
        )
        self._theme_button.pack(side="right", padx=(0, 8))

    def _init_sash(self) -> None:
        """启动时把分隔条设在 62%，让消息列表五列完整可见。"""
        if self._sash_initialized:
            return
        width = self._paned.winfo_width()
        if width < 100:
            self.after(50, self._init_sash)
            return
        self._paned.sashpos(0, int(width * 0.62))
        self._sash_initialized = True

    def set_theme(self, name: str) -> None:
        """应用明/暗主题；clam 主题保证各平台颜色可完全自定义。"""
        if name not in THEMES:
            raise ValueError(f"未知主题: {name}")
        self._theme = name
        c = THEMES[name]
        self.configure(bg=c["bg"])
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure(
            ".", background=c["bg"], foreground=c["fg"],
            fieldbackground=c["surface"], troughcolor=c["trough"],
            bordercolor=c["divider"],
        )
        style.configure("TFrame", background=c["bg"])
        style.configure("TPanedwindow", background=c["bg"])
        style.configure("App.TSeparator", background=c["divider"])
        style.configure(
            "Treeview", font=self._body_font, rowheight=_ROW_HEIGHT,
            background=c["surface"], foreground=c["fg"], fieldbackground=c["surface"],
            bordercolor=c["border"], lightcolor=c["surface"], darkcolor=c["surface"],
            selectforeground=c["select_fg"], selectbackground=c["select_bg"],
            relief="flat",
        )
        style.map(
            "Treeview",
            background=[("selected", c["select_bg"])],
            foreground=[("selected", c["select_fg"])],
        )
        style.configure(
            "Treeview.Heading", font=self._body_font,
            background=c["heading_bg"], foreground=c["muted"], relief="flat",
            padding=(8, 6),
        )
        style.map("Treeview.Heading", background=[("active", c["button_active"])])
        style.configure(
            "App.TButton", font=self._body_font,
            background=c["button_bg"], foreground=c["fg"], padding=(12, 4),
            relief="flat", borderwidth=1, bordercolor=c["divider"],
        )
        style.map(
            "App.TButton",
            background=[("active", c["button_active"]), ("disabled", c["bg"])],
            foreground=[("disabled", c["muted"])],
        )
        style.configure(
            "Icon.TButton", font=self._body_font,
            background=c["bg"], foreground=c["fg"], padding=(6, 3),
            relief="flat", borderwidth=0,
        )
        style.map(
            "Icon.TButton",
            background=[("active", c["button_active"])],
        )
        style.configure("Status.TLabel", font=self._body_font, background=c["bg"], foreground=c["fg"])
        style.configure(
            "Disclaimer.TLabel", font=self._small_font,
            background=c["bg"], foreground=c["muted"],
        )
        style.configure(
            "Vertical.TScrollbar", background=c["scroll_bg"], troughcolor=c["trough"],
            arrowcolor=c["muted"], bordercolor=c["trough"],
            lightcolor=c["scroll_bg"], darkcolor=c["scroll_bg"],
            gripcount=0,
        )
        self._card_left.configure(bg=c["border"])
        self._detail.configure(
            bg=c["surface"], fg=c["fg"], insertbackground=c["fg"],
            selectbackground=c["select_bg"], selectforeground=c["select_fg"],
            highlightbackground=c["border"], highlightcolor=c["accent"],
        )
        for sentiment in ("bullish", "bearish", "neutral"):
            self._tree.tag_configure(sentiment, foreground=c[sentiment])
        self._icon_sun = _make_sun_icon(self, c["fg"])
        self._icon_moon = _make_moon_icon(self, c["fg"])
        # 图案表示「点击后将切换到的模式」：日间显示月亮，夜间显示太阳
        self._theme_button.configure(
            image=self._icon_sun if name == "dark" else self._icon_moon
        )

    def toggle_theme(self) -> None:
        self.set_theme("light" if self._theme == "dark" else "dark")

    def _handle_close(self) -> None:
        if self._on_close is not None:
            self._on_close()
        self.destroy()

    def _handle_refresh(self) -> None:
        if self._on_refresh is None or str(self._refresh_button.cget("state")) == "disabled":
            return
        self._refresh_button.configure(state="disabled")
        self.set_status("正在刷新...")
        self.after(10, self._invoke_refresh)

    def _invoke_refresh(self) -> None:
        try:
            if self._on_refresh is not None:
                self._on_refresh()
        finally:
            self._refresh_button.configure(state="normal")

    def set_rows(self, rows: Sequence[Row]) -> None:
        self._rows = {row.message.id: row for row in rows}
        self._render_tree()

    def append_rows(self, rows: Sequence[Row]) -> None:
        self._rows.update({row.message.id: row for row in rows})
        self._render_tree()

    def set_status(self, text: str) -> None:
        self._status.configure(text=text)

    def _render_tree(self) -> None:
        selected = self._tree.selection()
        selected_id = self._tree.item(selected[0], "tags")[0] if selected else None
        for item in self._tree.get_children():
            self._tree.delete(item)
        for row in sort_rows(self._rows.values()):
            analysis = row.analysis
            sentiment = analysis.sentiment if analysis else None
            self._tree.insert(
                "",
                "end",
                iid=row.message.id,
                tags=(sentiment or "neutral",),
                values=(
                    _fmt_time(row.message.published_at),
                    SOURCE_LABELS.get(row.message.source, row.message.source),
                    format_sentiment(sentiment),
                    row.message.title,
                    summarize_hits(analysis),
                ),
            )
        if selected_id and self._tree.exists(selected_id):
            self._tree.selection_set(selected_id)
            self._render_detail(selected_id)
        else:
            self._render_detail(None)

    def _on_select(self, _event) -> None:
        selected = self._tree.selection()
        self._render_detail(selected[0] if selected else None)

    def _render_detail(self, message_id: str | None) -> None:
        lines: list[str] = []
        row = self._rows.get(message_id) if message_id else None
        if row is None:
            lines.append("选择左侧消息查看详情")
        else:
            msg = row.message
            analysis = row.analysis
            lines.extend([
                f"标题：{msg.title}",
                f"来源：{SOURCE_LABELS.get(msg.source, msg.source)}",
                f"发布时间(北京)：{_fmt_time(msg.published_at)}",
                f"抓取时间(北京)：{_fmt_time(msg.fetched_at)}",
                f"原文链接：{msg.url or '无'}",
                "",
                f"情绪：{format_sentiment(analysis.sentiment if analysis else None)}",
                f"判定依据：{analysis.reason if analysis else '尚未分析'}",
                f"命中词：{'、'.join(analysis.matched_terms) if analysis and analysis.matched_terms else '无'}",
                "",
                f"关联个股（{len(analysis.hits) if analysis else 0}）：" if analysis else "关联个股：尚未分析",
            ])
            if analysis:
                for hit in analysis.hits:
                    lines.extend([
                        f"  {hit.code} {hit.name}｜{format_sentiment(hit.direction)}｜强度 {hit.score:.2f}",
                        f"    依据：{hit.reason}",
                    ])
            lines.extend(["", DISCLAIMER])
        self._detail.configure(state="normal")
        self._detail.delete("1.0", "end")
        self._detail.insert("1.0", "\n".join(lines))
        self._detail.configure(state="disabled")

    def run(self) -> None:
        self.mainloop()
