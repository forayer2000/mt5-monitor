# -*- coding: utf-8 -*-
"""首页右侧黄金宏观日历面板。"""
from PySide6.QtCore import Signal, Qt
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from mt5_monitor.core.formatters import (
    CLR_GOLD,
    CLR_GREEN,
    CLR_MUTED,
    CLR_RED,
    CLR_VALUE,
)


class MacroCalendarPanel(QFrame):
    """可关闭的宏观日历侧栏。"""

    close_requested = Signal()
    refresh_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("MacroCalendarPanel")
        self.setMinimumWidth(360)
        self.setMaximumWidth(460)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(10)

        header = QHBoxLayout()
        title = QLabel("黄金日历")
        title.setObjectName("MacroTitle")
        self.refresh_button = QPushButton("更新")
        self.refresh_button.setObjectName("SmallDarkButton")
        self.refresh_button.clicked.connect(self.refresh_requested.emit)
        self.close_button = QPushButton("关闭")
        self.close_button.setObjectName("SmallDarkButton")
        self.close_button.clicked.connect(self.close_requested.emit)
        header.addWidget(title)
        header.addStretch(1)
        header.addWidget(self.refresh_button)
        header.addWidget(self.close_button)
        layout.addLayout(header)

        self.refresh_label = QLabel("最近更新时间：--")
        self.refresh_label.setObjectName("MacroMeta")
        layout.addWidget(self.refresh_label)

        self.scroll_area = QScrollArea(self)
        self.scroll_area.setObjectName("MacroScrollArea")
        self.scroll_area.setWidgetResizable(True)
        self.scroll_area.setFrameShape(QFrame.NoFrame)
        self.scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        self.scroll_content = QWidget(self.scroll_area)
        self.scroll_content.setObjectName("MacroScrollContent")
        content_layout = QVBoxLayout(self.scroll_content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(10)

        self.upcoming_title = QLabel("未来事件")
        self.upcoming_title.setObjectName("MacroSectionTitle")
        content_layout.addWidget(self.upcoming_title)
        self.upcoming_container = QVBoxLayout()
        self.upcoming_container.setSpacing(10)
        content_layout.addLayout(self.upcoming_container)

        self.recent_title = QLabel("已发生(2)")
        self.recent_title.setObjectName("MacroSectionTitle")
        content_layout.addWidget(self.recent_title)
        self.recent_container = QVBoxLayout()
        self.recent_container.setSpacing(10)
        content_layout.addLayout(self.recent_container)

        content_layout.addStretch(1)
        self.scroll_area.setWidget(self.scroll_content)
        layout.addWidget(self.scroll_area, stretch=1)

    def set_refreshing(self, refreshing):
        """切换手动更新按钮的忙碌状态，防止重复点击打出并发请求。"""
        refreshing = bool(refreshing)
        self.refresh_button.setEnabled(not refreshing)
        self.refresh_button.setText("更新中" if refreshing else "更新")

    def update_events(self, data):
        """用缓存/刷新结果重建未来事件和已发生事件区域。"""
        data = data or {}
        self.refresh_label.setText(
            f"最近更新时间：{data.get('last_refresh_time') or '--'}"
        )

        self._replace_event_widgets(
            self.upcoming_container,
            data.get("upcoming") or [],
            empty_text="未来 14 天暂无事件",
        )
        self._replace_event_widgets(
            self.recent_container,
            data.get("recent") or [],
            empty_text="暂无已发生缓存",
        )

    def _replace_event_widgets(self, layout, events, empty_text):
        """替换某个事件列表布局中的全部事件卡片。"""
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

        if not events:
            empty = QLabel(empty_text)
            empty.setObjectName("MacroEmpty")
            empty.setWordWrap(True)
            layout.addWidget(empty)
            return

        for event in events:
            layout.addWidget(MacroEventWidget(event, self))


class MacroEventWidget(QFrame):
    """单条宏观事件卡片。"""

    def __init__(self, event, parent=None):
        super().__init__(parent)
        self.setObjectName("MacroEventCard")
        self.setMinimumHeight(70)
        event = event or {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 9, 12, 9)
        layout.setSpacing(5)

        top = QHBoxLayout()
        top.setSpacing(8)
        tag = QLabel(str(event.get("impact_label") or "关注"))
        tag.setObjectName(self._tag_object_name(event))
        tag.setFixedHeight(20)
        tag.setMinimumWidth(42)
        tag.setAlignment(Qt.AlignCenter)
        title = QLabel(str(event.get("title") or "--"))
        title.setObjectName("MacroEventTitle")
        title.setWordWrap(True)
        top.addWidget(tag)
        top.addWidget(title, stretch=1)
        layout.addLayout(top)

        time_label = QLabel(
            f"{event.get('time') or '--'}  {event.get('distance') or ''}"
        )
        time_label.setObjectName("MacroEventTime")
        layout.addWidget(time_label)

    def _tag_object_name(self, event):
        """根据影响力和状态选择标签样式。"""
        if event.get("status") == "已公布":
            return "MacroTagDone"
        impact = int(event.get("impact", 0) or 0)
        if impact >= 95:
            return "MacroTagCritical"
        if impact >= 85:
            return "MacroTagHigh"
        return "MacroTagWatch"


MACRO_PANEL_STYLE = f"""
/* 宏观日历侧栏样式集中放在这里，便于和主窗口深色主题保持一致。 */
QFrame#MacroCalendarPanel {{
    background: #121622;
    border: 1px solid #2b3146;
    border-radius: 8px;
}}
QFrame#MacroCalendarPanel QLabel {{
    background: transparent;
}}
QScrollArea#MacroScrollArea {{
    background: transparent;
    border: none;
}}
QWidget#MacroScrollContent {{
    background: transparent;
}}
QLabel#MacroTitle {{
    color: {CLR_VALUE};
    font-size: 17px;
    font-weight: 700;
}}
QLabel#MacroMeta {{
    color: {CLR_MUTED};
    font-size: 12px;
}}
QLabel#MacroSectionTitle {{
    color: {CLR_VALUE};
    font-size: 13px;
    font-weight: 700;
    padding-top: 8px;
}}
QLabel#MacroEmpty {{
    color: {CLR_MUTED};
    font-size: 12px;
    padding: 8px;
}}
QFrame#MacroEventCard {{
    background: #171a29;
    border: 1px solid #252a3a;
    border-radius: 7px;
}}
QLabel#MacroEventTitle {{
    color: {CLR_VALUE};
    font-size: 13px;
    font-weight: 700;
}}
QLabel#MacroEventTime {{
    color: {CLR_GOLD};
    font-size: 12px;
}}
QScrollBar:vertical {{
    background: transparent;
    width: 8px;
    margin: 2px 0;
}}
QScrollBar::handle:vertical {{
    background: #343b52;
    border-radius: 4px;
    min-height: 44px;
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
    border: none;
    background: transparent;
}}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: transparent;
}}
QFrame#MacroCalendarPanel QLabel#MacroTagCritical,
QFrame#MacroCalendarPanel QLabel#MacroTagHigh,
QFrame#MacroCalendarPanel QLabel#MacroTagWatch,
QFrame#MacroCalendarPanel QLabel#MacroTagDone {{
    border-radius: 4px;
    padding: 2px 6px;
    font-size: 12px;
    font-weight: 700;
}}
QFrame#MacroCalendarPanel QLabel#MacroTagCritical {{
    color: #ffffff;
    background: {CLR_RED};
}}
QFrame#MacroCalendarPanel QLabel#MacroTagHigh {{
    color: #111827;
    background: {CLR_GOLD};
}}
QFrame#MacroCalendarPanel QLabel#MacroTagWatch {{
    color: #ffffff;
    background: #3b82f6;
}}
QFrame#MacroCalendarPanel QLabel#MacroTagDone {{
    color: #07130d;
    background: {CLR_GREEN};
}}
QPushButton#SmallDarkButton {{
    background: #20263a;
    color: {CLR_VALUE};
    border: 1px solid #2b3146;
    border-radius: 5px;
    padding: 5px 10px;
    font-weight: 600;
}}
QPushButton#SmallDarkButton:hover {{
    background: #273149;
}}
QPushButton#SmallDarkButton:disabled {{
    background: #171a29;
    color: {CLR_MUTED};
    border: 1px solid #252a3a;
}}
"""
