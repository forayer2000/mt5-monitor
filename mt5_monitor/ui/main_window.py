# -*- coding: utf-8 -*-
"""主窗口和首页交互控制。

这个文件是 Qt UI 的中枢，负责把几个独立服务串起来：

- MT5SyncService：后台读取 MT5 多账号数据。
- MacroCalendarService：后台刷新黄金相关宏观事件。
- AccountListModel/Delegate：卡片列表渲染和分页。
- settings_store：用户设置持久化。

UI 线程只负责展示和调度；真正耗时的 MT5/网络读取都放在线程里执行，完成后
通过 Qt Signal 回到主线程更新界面。
"""
import ctypes
import ctypes.wintypes
import datetime
import os
import threading

from PySide6.QtCore import QEvent, QObject, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QFrame,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app_logging import logger

from mt5_monitor.config import (
    APP_VERSION,
    DEFAULT_AUTO_PAGE_ENABLED,
    DEFAULT_AUTO_PAGE_SECONDS,
    DEFAULT_MACRO_CALENDAR_VISIBLE,
    DEFAULT_REFRESH_MINUTES,
    MAX_AUTO_PAGE_SECONDS,
    MAX_REFRESH_MINUTES,
    MIN_AUTO_PAGE_SECONDS,
    MIN_REFRESH_MINUTES,
)
from mt5_monitor.macro.service import (
    MacroCalendarService,
    is_refresh_due,
    seconds_until_next_refresh,
)
from mt5_monitor.core.formatters import (
    CLR_ACCENT,
    CLR_BG,
    CLR_CARD_B,
    CLR_GRID,
    CLR_MUTED,
    CLR_VALUE,
)
from mt5_monitor.mt5.sync_service import MT5SyncService, SyncCallbacks
from mt5_monitor.storage.exporter import export_monitor_xlsx
from mt5_monitor.storage.settings_store import load_settings, save_settings
from mt5_monitor.ui.account_cards import (
    AccountCardDelegate,
    AccountListModel,
    AccountListView,
)
from mt5_monitor.ui.app_icon import get_app_icon, get_app_icon_path
from mt5_monitor.ui.logo import GoldLogo
from mt5_monitor.ui.macro_calendar import MACRO_PANEL_STYLE, MacroCalendarPanel


class SyncBridge(QObject):
    """MT5 同步线程到 UI 线程的信号桥。"""

    status = Signal(str)
    account = Signal(dict)
    finished = Signal(dict)
    failed = Signal(str)


class MacroBridge(QObject):
    """宏观日历刷新线程到 UI 线程的信号桥。"""

    updated = Signal(dict)


class TitleBar(QWidget):
    """自绘无边框标题栏。

    Windows 无边框窗口需要自己处理拖动、最大化、最小化和关闭按钮。这里单独
    抽出来，避免 MainWindow 混入太多标题栏细节。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("TitleBar")
        self.setFixedHeight(36)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 0, 0, 0)
        layout.setSpacing(8)

        self.icon_label = GoldLogo(22, self)
        self.title_label = QLabel(f"MT5 多账户监控 {APP_VERSION}")
        self.title_label.setObjectName("WindowTitleLabel")
        layout.addWidget(self.icon_label)
        layout.addWidget(self.title_label)
        layout.addStretch(1)

        self.min_button = QToolButton()
        self.min_button.setText("-")
        self.min_button.setObjectName("TitleButton")
        self.min_button.clicked.connect(self.window().showMinimized)
        self.max_button = QToolButton()
        self.max_button.setText("□")
        self.max_button.setObjectName("TitleButton")
        self.max_button.clicked.connect(self.toggle_maximized)
        self.close_button = QToolButton()
        self.close_button.setText("X")
        self.close_button.setObjectName("CloseTitleButton")
        self.close_button.clicked.connect(self.window().close)

        layout.addWidget(self.min_button)
        layout.addWidget(self.max_button)
        layout.addWidget(self.close_button)

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.toggle_maximized()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and self.window().windowHandle():
            self.window().windowHandle().startSystemMove()
            event.accept()
            return
        super().mousePressEvent(event)

    def toggle_maximized(self):
        window = self.window()
        if window.isMaximized():
            window.showNormal()
        else:
            window.showMaximized()
        self.sync_window_state()

    def sync_window_state(self):
        self.max_button.setText("❐" if self.window().isMaximized() else "□")


class MainWindow(QMainWindow):
    """应用主窗口。"""

    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"MT5 多账户监控 {APP_VERSION}")
        self.setWindowIcon(get_app_icon())
        self._native_icon_handles = []
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
        self.resize(1680, 860)
        self.setMinimumSize(1280, 620)

        self.settings = load_settings()
        self.refresh_interval_minutes = int(
            self.settings.get("auto_refresh_minutes", DEFAULT_REFRESH_MINUTES)
        )
        self.auto_page_enabled = bool(
            self.settings.get("auto_page_enabled", DEFAULT_AUTO_PAGE_ENABLED)
        )
        self.auto_page_seconds = int(
            self.settings.get("auto_page_seconds", DEFAULT_AUTO_PAGE_SECONDS)
        )
        self.macro_calendar_visible = bool(
            self.settings.get(
                "macro_calendar_visible",
                DEFAULT_MACRO_CALENDAR_VISIBLE,
            )
        )
        self.countdown_seconds = self.refresh_interval_minutes * 60
        self.cards_per_page = 1
        self.is_syncing = False
        self.sync_thread = None
        self.sync_target_login = ""
        self.is_macro_refreshing = False
        self.macro_refresh_manual = False
        self.macro_thread = None

        self.sync_service = MT5SyncService()
        self.macro_service = MacroCalendarService()
        self.model = AccountListModel(self)
        self.model.load_records(self.sync_service.all_accounts())

        self.bridge = SyncBridge()
        self.bridge.status.connect(self.set_status)
        self.bridge.account.connect(self.on_account_update)
        self.bridge.finished.connect(self.on_sync_finished)
        self.bridge.failed.connect(self.on_sync_failed)
        self.macro_bridge = MacroBridge()
        self.macro_bridge.updated.connect(self.on_macro_events_updated)

        self._build_ui()
        self._apply_style()

        self.auto_page_timer = QTimer(self)
        self.auto_page_timer.timeout.connect(self.on_auto_page_tick)
        self.apply_auto_page_state(show_status=False)

        self.macro_refresh_timer = QTimer(self)
        self.macro_refresh_timer.setSingleShot(True)
        self.macro_refresh_timer.timeout.connect(self.on_scheduled_macro_refresh)
        self.macro_panel.update_events(self.macro_service.load_cache())
        self.schedule_next_macro_refresh()

        self.macro_cache_cleanup_timer = QTimer(self)
        self.macro_cache_cleanup_timer.timeout.connect(self.cleanup_macro_cache)
        self.macro_cache_cleanup_timer.start(6 * 60 * 60 * 1000)

        self.countdown_timer = QTimer(self)
        self.countdown_timer.timeout.connect(self.on_countdown_tick)
        self.countdown_timer.start(1000)

        QTimer.singleShot(300, lambda: self.start_sync(manual=False))
        QTimer.singleShot(1200, self.refresh_macro_calendar_on_start)
        QTimer.singleShot(2500, self.cleanup_macro_cache)
        QTimer.singleShot(0, self.apply_native_window_icon)

    def apply_native_window_icon(self):
        """在 Windows 任务栏/Alt-Tab 层面强制设置 ico。

        Qt 的 setWindowIcon 有时只影响窗口内部图标，任务栏仍显示默认图标。
        这里通过 Win32 WM_SETICON 再设置一次大小图标。
        """
        if os.name != "nt":
            return
        try:
            hwnd = int(self.winId())
            icon_path = get_app_icon_path()
            image_icon = 1
            lr_loadfromfile = 0x0010
            wm_seticon = 0x0080
            icon_small = 0
            icon_big = 1
            handles = []
            for size, icon_type in ((16, icon_small), (32, icon_big)):
                handle = ctypes.windll.user32.LoadImageW(
                    None,
                    icon_path,
                    image_icon,
                    size,
                    size,
                    lr_loadfromfile,
                )
                if handle:
                    ctypes.windll.user32.SendMessageW(
                        hwnd,
                        wm_seticon,
                        icon_type,
                        handle,
                    )
                    handles.append(handle)
            self._native_icon_handles = handles
        except Exception as exc:
            logger.exception("Failed to apply native window icon: %s", exc)

    def _build_ui(self):
        """创建首页布局。

        页面采用“左侧账号列表 + 右侧黄金日历”的左右布局；右侧日历可关闭，
        关闭后账号卡片区域自动扩展。
        """
        root = QWidget(self)
        root.setObjectName("RootWidget")
        outer_layout = QVBoxLayout(root)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)
        self.setCentralWidget(root)

        self.title_bar = TitleBar(self)
        outer_layout.addWidget(self.title_bar)

        content = QWidget(root)
        content.setObjectName("ContentWidget")
        outer_layout.addWidget(content, stretch=1)

        layout = QVBoxLayout(content)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        header = QHBoxLayout()
        self.header_logo = GoldLogo(34, content)
        self.title_label = QLabel("MT5 多账户监控")
        self.title_label.setObjectName("TitleLabel")
        self.version_label = QLabel(APP_VERSION)
        self.version_label.setObjectName("VersionLabel")
        self.open_calendar_button = QPushButton("显示日历")
        self.open_calendar_button.setObjectName("SmallDarkButton")
        self.open_calendar_button.clicked.connect(self.show_macro_calendar)
        header.addWidget(self.header_logo)
        header.addWidget(self.title_label)
        header.addWidget(self.version_label)
        header.addStretch(1)
        header.addWidget(self.open_calendar_button)
        layout.addLayout(header)

        body = QWidget(content)
        self.body_layout = QHBoxLayout(body)
        self.body_layout.setContentsMargins(0, 0, 0, 0)
        self.body_layout.setSpacing(12)
        self.account_panel = QWidget(body)
        account_layout = QVBoxLayout(self.account_panel)
        account_layout.setContentsMargins(0, 0, 0, 0)
        account_layout.setSpacing(0)

        self.list_view = AccountListView(self.account_panel)
        self.card_delegate = AccountCardDelegate(self.list_view)
        self.list_view.setModel(self.model)
        self.list_view.setItemDelegate(self.card_delegate)
        self.list_view.set_card_delegate(self.card_delegate)
        self.list_view.refresh_requested.connect(self.refresh_account_from_card)
        self.list_view.setSelectionMode(QAbstractItemView.NoSelection)
        self.list_view.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.list_view.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list_view.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.list_view.setResizeMode(AccountListView.Adjust)
        self.list_view.setFrameShape(QFrame.NoFrame)
        self.list_view.setUniformItemSizes(True)
        self.list_view.setSpacing(0)
        self.list_view.viewport().installEventFilter(self)
        account_layout.addWidget(self.list_view, stretch=1)
        self.body_layout.addWidget(self.account_panel, stretch=1)

        self.macro_panel = MacroCalendarPanel(body)
        self.macro_panel.close_requested.connect(self.hide_macro_calendar)
        self.macro_panel.refresh_requested.connect(
            lambda: self.start_macro_refresh(manual=True)
        )
        self.body_layout.addWidget(self.macro_panel)
        layout.addWidget(body, stretch=1)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(12)
        self.refresh_button = QPushButton("刷新全部")
        self.refresh_button.clicked.connect(lambda: self.start_sync(manual=True))
        self.export_button = QPushButton("导出")
        self.export_button.clicked.connect(self.export_xlsx)
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(MIN_REFRESH_MINUTES, MAX_REFRESH_MINUTES)
        self.interval_spin.setValue(self.refresh_interval_minutes)
        self.interval_spin.setSuffix(" 分钟")
        self.interval_spin.valueChanged.connect(self.on_interval_changed)
        self.countdown_label = QLabel("")
        self.countdown_label.setObjectName("MutedLabel")

        self.prev_page_button = QPushButton("上一页")
        self.prev_page_button.setObjectName("PageButton")
        self.prev_page_button.clicked.connect(self.previous_page)
        self.page_label = QLabel("1 / 1")
        self.page_label.setObjectName("PageLabel")
        self.page_label.setAlignment(Qt.AlignCenter)
        self.next_page_button = QPushButton("下一页")
        self.next_page_button.setObjectName("PageButton")
        self.next_page_button.clicked.connect(self.next_page)

        self.auto_page_checkbox = QCheckBox("自动翻页")
        self.auto_page_checkbox.setChecked(self.auto_page_enabled)
        self.auto_page_checkbox.toggled.connect(self.on_auto_page_toggled)
        self.auto_page_seconds_spin = QSpinBox()
        self.auto_page_seconds_spin.setRange(
            MIN_AUTO_PAGE_SECONDS, MAX_AUTO_PAGE_SECONDS
        )
        self.auto_page_seconds_spin.setValue(self.auto_page_seconds)
        self.auto_page_seconds_spin.setSuffix("s")
        self.auto_page_seconds_spin.valueChanged.connect(
            self.on_auto_page_seconds_changed
        )

        self.status_label = QLabel("待同步")
        self.status_label.setObjectName("StatusLabel")

        toolbar.addWidget(self.refresh_button)
        toolbar.addWidget(self.export_button)
        toolbar.addSpacing(18)
        toolbar.addWidget(QLabel("自动同步"))
        toolbar.addWidget(self.interval_spin)
        toolbar.addWidget(self.countdown_label)
        toolbar.addSpacing(16)
        toolbar.addWidget(self.prev_page_button)
        toolbar.addWidget(self.page_label)
        toolbar.addWidget(self.next_page_button)
        toolbar.addSpacing(16)
        toolbar.addWidget(self.auto_page_checkbox)
        toolbar.addWidget(QLabel("间隔"))
        toolbar.addWidget(self.auto_page_seconds_spin)
        toolbar.addStretch(1)
        toolbar.addWidget(self.status_label)
        layout.addLayout(toolbar)

        self.update_countdown_label()
        self.apply_macro_calendar_visibility(save=False)
        QTimer.singleShot(0, self.recalculate_card_layout)

    def _apply_style(self):
        """集中应用主窗口样式。"""
        self.setStyleSheet(
            f"""
            QMainWindow, QWidget {{
                background: {CLR_BG};
                color: {CLR_VALUE};
                font-family: "Microsoft YaHei", "Segoe UI";
                font-size: 14px;
            }}
            QWidget#RootWidget {{
                background: {CLR_BG};
                border: 1px solid #2b3146;
            }}
            QWidget#ContentWidget {{
                background: {CLR_BG};
                border: none;
            }}
            QWidget#TitleBar {{
                background: #0d1017;
                border-bottom: 1px solid #252a3a;
            }}
            QLabel#WindowIconLabel {{
                color: {CLR_ACCENT};
                font-size: 13px;
                padding-left: 2px;
            }}
            QLabel#WindowTitleLabel {{
                color: {CLR_VALUE};
                font-size: 13px;
                font-weight: 500;
            }}
            QToolButton#TitleButton, QToolButton#CloseTitleButton {{
                background: transparent;
                color: {CLR_VALUE};
                border: none;
                border-radius: 0;
                padding: 0;
                min-width: 46px;
                min-height: 36px;
                font-size: 13px;
            }}
            QToolButton#TitleButton:hover {{
                background: #20263a;
            }}
            QToolButton#CloseTitleButton:hover {{
                background: #dc2626;
                color: #ffffff;
            }}
            QLabel#TitleLabel {{
                color: #ffffff;
                font-size: 22px;
                font-weight: 700;
            }}
            QLabel#VersionLabel {{
                color: {CLR_MUTED};
                padding-left: 12px;
                font-size: 13px;
            }}
            QLabel#MutedLabel {{
                color: {CLR_MUTED};
            }}
            QLabel#StatusLabel {{
                color: {CLR_MUTED};
            }}
            QPushButton {{
                background: {CLR_ACCENT};
                color: #ffffff;
                border: none;
                border-radius: 5px;
                padding: 8px 14px;
                font-weight: 600;
            }}
            QPushButton:hover {{
                background: #2563eb;
            }}
            QPushButton:disabled {{
                background: {CLR_GRID};
                color: {CLR_MUTED};
            }}
            QPushButton#PageButton {{
                background: #20263a;
                color: {CLR_VALUE};
                border: 1px solid #2b3146;
                border-radius: 5px;
                padding: 7px 12px;
                font-weight: 600;
            }}
            QPushButton#PageButton:hover {{
                background: #273149;
            }}
            QPushButton#PageButton:disabled {{
                background: #171a29;
                color: {CLR_MUTED};
                border: 1px solid #252a3a;
            }}
            QLabel#PageLabel {{
                color: {CLR_VALUE};
                min-width: 52px;
                qproperty-alignment: AlignCenter;
            }}
            QSpinBox {{
                background: #171a29;
                color: {CLR_VALUE};
                border: 1px solid #2b3146;
                border-radius: 5px;
                padding: 5px 8px;
                min-width: 82px;
            }}
            QSpinBox::up-button, QSpinBox::down-button {{
                background: #20263a;
                border-left: 1px solid #2b3146;
                width: 22px;
            }}
            QSpinBox::up-button {{
                border-top-right-radius: 5px;
            }}
            QSpinBox::down-button {{
                border-bottom-right-radius: 5px;
            }}
            QCheckBox {{
                color: {CLR_MUTED};
                spacing: 8px;
            }}
            QCheckBox::indicator {{
                width: 32px;
                height: 18px;
                border-radius: 9px;
                background: #2b3146;
            }}
            QCheckBox::indicator:checked {{
                background: {CLR_ACCENT};
            }}
            QListView {{
                background: {CLR_BG};
                color: {CLR_VALUE};
                border: 1px solid #2b3146;
                border-radius: 6px;
                outline: none;
            }}
            QListView:focus {{
                border: 1px solid #2b3146;
            }}
            QListView::viewport {{
                background: {CLR_BG};
                border: none;
            }}
            QListView::item {{
                border: none;
                padding: 0;
                margin: 0;
            }}
            QAbstractScrollArea {{
                border: none;
                background: {CLR_BG};
            }}
            QScrollBar:vertical {{
                background: {CLR_BG};
                border: none;
                width: 12px;
                margin: 4px 1px 4px 1px;
            }}
            QScrollBar::handle:vertical {{
                background: #343b52;
                border-radius: 5px;
                min-height: 56px;
            }}
            QScrollBar::handle:vertical:hover {{
                background: #46506b;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
                border: none;
                background: transparent;
            }}
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
                background: transparent;
            }}
            {MACRO_PANEL_STYLE}
            """
        )

    def eventFilter(self, watched, event):
        if watched == self.list_view.viewport() and event.type() == QEvent.Resize:
            QTimer.singleShot(0, self.recalculate_card_layout)
            return False

        return super().eventFilter(watched, event)

    def showEvent(self, event):
        super().showEvent(event)
        self.apply_windows_dark_frame()
        self.title_bar.sync_window_state()
        QTimer.singleShot(0, self.recalculate_card_layout)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.WindowStateChange:
            self.title_bar.sync_window_state()
            QTimer.singleShot(0, self.recalculate_card_layout)

    def apply_windows_dark_frame(self):
        if os.name != "nt":
            return
        try:
            hwnd = int(self.winId())
            value = ctypes.c_int(1)
            for attribute in (20, 19):
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd,
                    attribute,
                    ctypes.byref(value),
                    ctypes.sizeof(value),
                )

            dark_bg = ctypes.c_int(0x17110F)
            dark_border = ctypes.c_int(0x46312B)
            light_text = ctypes.c_int(0xF0E8E2)
            for attribute, color in (
                (34, dark_border),
                (35, dark_bg),
                (36, light_text),
            ):
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    hwnd,
                    attribute,
                    ctypes.byref(color),
                    ctypes.sizeof(color),
                )
        except Exception as exc:
            logger.debug("Unable to apply dark window frame: %s", exc)

    def nativeEvent(self, event_type, message):
        if os.name != "nt" or self.isMaximized():
            return super().nativeEvent(event_type, message)

        try:
            msg = ctypes.wintypes.MSG.from_address(int(message))
        except Exception:
            return super().nativeEvent(event_type, message)

        wm_nchittest = 0x0084
        if msg.message != wm_nchittest:
            return super().nativeEvent(event_type, message)

        border = 7
        x = ctypes.c_short(msg.lParam & 0xFFFF).value
        y = ctypes.c_short((msg.lParam >> 16) & 0xFFFF).value
        rect = self.frameGeometry()

        left = rect.left() <= x < rect.left() + border
        right = rect.right() - border < x <= rect.right()
        top = rect.top() <= y < rect.top() + border
        bottom = rect.bottom() - border < y <= rect.bottom()

        ht_left = 10
        ht_right = 11
        ht_top = 12
        ht_top_left = 13
        ht_top_right = 14
        ht_bottom = 15
        ht_bottom_left = 16
        ht_bottom_right = 17

        if top and left:
            return True, ht_top_left
        if top and right:
            return True, ht_top_right
        if bottom and left:
            return True, ht_bottom_left
        if bottom and right:
            return True, ht_bottom_right
        if left:
            return True, ht_left
        if right:
            return True, ht_right
        if top:
            return True, ht_top
        if bottom:
            return True, ht_bottom

        return super().nativeEvent(event_type, message)

    def recalculate_card_layout(self):
        """根据当前列表可视高度重新计算一页能放几张卡片。

        不能写死 4 张：客户屏幕高度、DPI、是否显示日历都会影响实际容量。
        """
        viewport_height = self.list_view.viewport().height()
        if viewport_height <= 0:
            return

        item_height = self.card_delegate.DEFAULT_CARD_HEIGHT
        cards_per_page = max(1, viewport_height // item_height)
        self.cards_per_page = cards_per_page

        if self.card_delegate.set_card_height(item_height):
            self.list_view.doItemsLayout()
            self.list_view.viewport().update()
        self.model.set_page_size(cards_per_page)
        self.update_page_controls()

    def update_page_controls(self):
        """刷新页码、上一页/下一页按钮状态和当前模型窗口。"""
        if not hasattr(self, "page_label"):
            return
        page_count = self.model.page_count()
        current_page = self.model.page_index() + 1
        total_count = self.model.total_count()
        self.page_label.setText(f"{current_page} / {page_count}")
        has_multiple_pages = page_count > 1
        self.prev_page_button.setEnabled(has_multiple_pages)
        self.next_page_button.setEnabled(has_multiple_pages)
        if total_count:
            self.page_label.setToolTip(
                f"共 {total_count} 个账号，每页 {self.model.page_size()} 个"
            )
        else:
            self.page_label.setToolTip("暂无账号")

    def previous_page(self):
        if self.model.previous_page():
            self.update_page_controls()

    def next_page(self):
        if self.model.next_page():
            self.update_page_controls()

    def on_interval_changed(self, value):
        self.refresh_interval_minutes = int(value)
        self.countdown_seconds = self.refresh_interval_minutes * 60
        self.update_countdown_label()
        self.save_current_settings()

    def on_auto_page_toggled(self, checked):
        self.auto_page_enabled = bool(checked)
        self.save_current_settings()
        self.apply_auto_page_state()

    def on_auto_page_seconds_changed(self, value):
        self.auto_page_seconds = int(value)
        self.save_current_settings()
        self.apply_auto_page_state(show_status=False)

    def save_current_settings(self):
        save_settings({
            "auto_refresh_minutes": self.refresh_interval_minutes,
            "auto_page_enabled": self.auto_page_enabled,
            "auto_page_seconds": self.auto_page_seconds,
            "macro_calendar_visible": self.macro_calendar_visible,
        })

    def apply_macro_calendar_visibility(self, save=True):
        if not hasattr(self, "macro_panel"):
            return
        self.macro_panel.setVisible(self.macro_calendar_visible)
        self.open_calendar_button.setVisible(not self.macro_calendar_visible)
        if save:
            self.save_current_settings()
        QTimer.singleShot(0, self.recalculate_card_layout)

    def hide_macro_calendar(self):
        self.macro_calendar_visible = False
        self.apply_macro_calendar_visibility()

    def show_macro_calendar(self):
        self.macro_calendar_visible = True
        self.apply_macro_calendar_visibility()

    def refresh_macro_calendar_on_start(self):
        """应用启动后的宏观日历刷新策略。

        如果没有缓存、从未刷新过，或距离上次刷新已超过 1 小时，就立即后台
        刷新一次；否则直接用缓存，避免每次打开都访问网络。
        """
        cache = self.macro_service.load_cache()
        if (
            not self._macro_cache_has_events(cache)
            or not cache.get("last_refresh_time")
            or is_refresh_due(cache)
        ):
            self.start_macro_refresh()

    @staticmethod
    def _macro_cache_has_events(cache):
        return bool((cache or {}).get("upcoming") or (cache or {}).get("recent"))

    def schedule_next_macro_refresh(self):
        """安排下一次宏观日历自动刷新，并立即用缓存刷新 UI。"""
        cache = self.macro_service.load_cache()
        seconds = seconds_until_next_refresh(cache)
        self.macro_panel.update_events(cache)
        self.macro_panel.set_refreshing(self.is_macro_refreshing)
        self.macro_refresh_timer.start(seconds * 1000)

    def on_scheduled_macro_refresh(self):
        self.start_macro_refresh()

    def start_macro_refresh(self, manual=False):
        """启动宏观日历后台刷新线程。"""
        if self.is_macro_refreshing:
            if manual:
                self.set_status("日历更新中")
            return
        self.is_macro_refreshing = True
        self.macro_refresh_manual = bool(manual)
        self.macro_panel.set_refreshing(True)
        if manual:
            self.set_status("更新日历")

        def run():
            data = self.macro_service.refresh()
            self.macro_bridge.updated.emit(data)

        self.macro_thread = threading.Thread(target=run, daemon=True)
        self.macro_thread.start()

    def on_macro_events_updated(self, data):
        was_manual = self.macro_refresh_manual
        self.is_macro_refreshing = False
        self.macro_refresh_manual = False
        self.macro_panel.set_refreshing(False)
        self.macro_panel.update_events(data)
        self.schedule_next_macro_refresh()
        if was_manual:
            self.set_status("日历已更新" if data.get("ok") else "日历更新失败")

    def cleanup_macro_cache(self):
        try:
            self.macro_panel.update_events(self.macro_service.cleanup_cache())
        except Exception as exc:
            logger.exception("Macro cache cleanup failed: %s", exc)

    def apply_auto_page_state(self, show_status=True):
        """启停自动翻页。

        自动翻页按页切换，不再连续滚动像素，能明显降低 DWM/GPU 重绘压力。
        """
        if not hasattr(self, "auto_page_timer"):
            return

        if self.auto_page_enabled:
            self.auto_page_timer.start(max(1, self.auto_page_seconds) * 1000)
            self.auto_page_seconds_spin.setEnabled(True)
            if show_status:
                self.set_status(f"自动翻页 {self.auto_page_seconds}s")
            return

        self.auto_page_timer.stop()
        self.auto_page_seconds_spin.setEnabled(False)
        if show_status:
            self.set_status("自动翻页关闭")

    def on_auto_page_tick(self):
        self.recalculate_card_layout()
        if self.model.next_page():
            self.update_page_controls()

    def update_countdown_label(self):
        minutes, seconds = divmod(max(0, self.countdown_seconds), 60)
        self.countdown_label.setText(f"下次自动同步：{minutes:02d}:{seconds:02d}")

    def on_countdown_tick(self):
        if self.is_syncing:
            self.update_countdown_label()
            return
        self.countdown_seconds -= 1
        if self.countdown_seconds <= 0:
            self.start_sync(manual=False)
        self.update_countdown_label()

    def set_status(self, text):
        self.status_label.setText(text)
        logger.info("UI status: %s", text)

    def set_sync_controls_enabled(self, enabled):
        self.refresh_button.setEnabled(enabled)
        self.export_button.setEnabled(enabled)
        self.interval_spin.setEnabled(enabled)

    def start_sync(self, manual=False, target_login=None):
        """启动 MT5 账号同步线程。

        manual=True 表示用户主动刷新，会重置倒计时并忽略授权冷却；target_login
        仅刷新单张卡片。
        """
        if self.is_syncing:
            self.set_status("同步中")
            return

        self.is_syncing = True
        self.sync_target_login = str(target_login or "")
        self.list_view.set_busy_refresh_login(self.sync_target_login or "*")
        self.set_sync_controls_enabled(False)
        self.set_status(
            f"刷新账号 {target_login}"
            if target_login
            else "同步全部账号"
        )

        def run():
            try:
                callbacks = SyncCallbacks(
                    on_status=self.bridge.status.emit,
                    on_account=self.bridge.account.emit,
                    on_finished=self.bridge.finished.emit,
                )
                self.sync_service.sync(
                    manual=manual,
                    target_login=target_login,
                    callbacks=callbacks,
                )
            except Exception as exc:
                logger.exception("Sync thread failed: %s", exc)
                self.bridge.failed.emit(str(exc))

        self.sync_thread = threading.Thread(target=run, daemon=True)
        self.sync_thread.start()

    def on_account_update(self, record):
        self.model.upsert(record)
        self.update_page_controls()

    def on_sync_finished(self, result):
        self.is_syncing = False
        self.sync_target_login = ""
        self.list_view.set_busy_refresh_login("")
        self.set_sync_controls_enabled(True)
        self.recalculate_card_layout()
        self.countdown_seconds = self.refresh_interval_minutes * 60
        self.update_countdown_label()
        if result.get("ok"):
            self.set_status(f"同步完成 {result.get('processed', 0)} 个")
        else:
            self.set_status(f"同步未完成 {result.get('message', 'unknown')}")

    def on_sync_failed(self, message):
        self.is_syncing = False
        self.sync_target_login = ""
        self.list_view.set_busy_refresh_login("")
        self.set_sync_controls_enabled(True)
        self.recalculate_card_layout()
        self.countdown_seconds = self.refresh_interval_minutes * 60
        self.update_countdown_label()
        self.set_status("同步失败")
        QMessageBox.warning(self, "同步失败", message)

    def refresh_account_from_card(self, login):
        """卡片右上角“刷新”按钮入口，只刷新对应账号。"""
        login = str(login or "").strip()
        if not login:
            return
        self.start_sync(manual=True, target_login=login)

    def export_xlsx(self):
        """导出当前账号监控数据到 XLSX。"""
        records = self.model.all_records()
        if not records:
            QMessageBox.information(
                self, "导出", "暂无账号数据，请先同步。"
            )
            return

        directory = QFileDialog.getExistingDirectory(self, "选择导出目录")
        if not directory:
            self.set_status("导出取消")
            return

        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        filepath = os.path.join(directory, f"MT5账户监控_{timestamp}.xlsx")
        try:
            summary_count, cash_flow_count = export_monitor_xlsx(filepath, records)
        except Exception as exc:
            logger.exception("XLSX export failed: %s", exc)
            QMessageBox.warning(self, "导出失败", str(exc))
            self.set_status("导出失败")
            return

        self.set_status(f"已导出 {filepath}")
        QMessageBox.information(
            self,
            "导出",
            (
                f"账户 {summary_count} 条，"
                f"流水 {cash_flow_count} 条。\n{filepath}"
            ),
        )

    def closeEvent(self, event):
        """关闭窗口前保存用户设置。"""
        try:
            self.save_current_settings()
        except Exception as exc:
            logger.exception("Failed to save settings on close: %s", exc)
        super().closeEvent(event)
