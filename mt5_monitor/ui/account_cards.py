# -*- coding: utf-8 -*-
"""账号卡片列表。

这里没有使用普通表格，而是用 QListView + QStyledItemDelegate 自绘卡片：

- Model 只负责维护全量账号和当前页账号。
- View 负责鼠标命中检测，把卡片右上角刷新按钮转换成 refresh_requested 信号。
- Delegate 负责真正绘制两行卡片、颜色、字段和值。

这种拆分能让分页、刷新按钮、卡片视觉互不耦合。
"""
from PySide6.QtCore import QAbstractListModel, QModelIndex, QRect, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPen
from PySide6.QtWidgets import QListView, QStyle, QStyledItemDelegate

from account_cache import login_sort_key

from mt5_monitor.core.columns import COLUMNS
from mt5_monitor.core.formatters import (
    CLR_ACCENT,
    CLR_CARD_A,
    CLR_CARD_B,
    CLR_GRID,
    CLR_MUTED,
    CLR_TITLE,
    CLR_VALUE,
)

ACCOUNT_RECORD_ROLE = Qt.UserRole + 1


class AccountListModel(QAbstractListModel):
    """账号分页模型。

    _records 保存全量数据；_visible_logins 只保存当前页需要绘制的账号。这样
    自动翻页时不需要滚动 QListView，只切换模型窗口即可，性能更稳。
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._records = {}
        self._all_logins = []
        self._visible_logins = []
        self._page_size = 1
        self._page_index = 0

    def rowCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        return len(self._visible_logins)

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid() or index.row() >= len(self._visible_logins):
            return None

        record = self._records.get(self._visible_logins[index.row()], {})
        if role == ACCOUNT_RECORD_ROLE:
            return record
        if role == Qt.DisplayRole:
            return str(record.get("login", ""))
        return None

    def upsert(self, record):
        """插入或更新单个账号记录。"""
        login = str(record.get("login", "")).strip()
        if not login:
            return

        previous = self._records.get(login)
        self._records[login] = dict(record)
        if previous != record:
            self.beginResetModel()
            self._rebuild_all_logins()
            self._refresh_visible_logins()
            self.endResetModel()

    def load_records(self, records):
        self.beginResetModel()
        self._records = {
            str(record.get("login")): dict(record)
            for record in records
            if record.get("login") is not None
        }
        self._rebuild_all_logins()
        self._refresh_visible_logins()
        self.endResetModel()

    def get_record(self, row):
        if 0 <= row < len(self._visible_logins):
            return self._records.get(self._visible_logins[row], {})
        return {}

    def get_login(self, row):
        record = self.get_record(row)
        return str(record.get("login", "")) if record else ""

    def all_records(self):
        return [self._records[login] for login in self._all_logins]

    def total_count(self):
        return len(self._all_logins)

    def page_index(self):
        return self._page_index

    def page_size(self):
        return self._page_size

    def page_count(self):
        if not self._all_logins:
            return 1
        return (len(self._all_logins) + self._page_size - 1) // self._page_size

    def set_page_size(self, page_size):
        """设置每页卡片数量，并保证当前页不越界。"""
        page_size = max(1, int(page_size))
        if page_size == self._page_size:
            return False
        self.beginResetModel()
        self._page_size = page_size
        self._page_index = min(self._page_index, self.page_count() - 1)
        self._refresh_visible_logins()
        self.endResetModel()
        return True

    def set_page(self, page_index):
        page_index = max(0, min(int(page_index), self.page_count() - 1))
        if page_index == self._page_index:
            return False
        self.beginResetModel()
        self._page_index = page_index
        self._refresh_visible_logins()
        self.endResetModel()
        return True

    def next_page(self):
        if self.page_count() <= 1:
            return False
        return self.set_page((self._page_index + 1) % self.page_count())

    def previous_page(self):
        if self.page_count() <= 1:
            return False
        return self.set_page((self._page_index - 1) % self.page_count())

    def _rebuild_all_logins(self):
        self._all_logins = sorted(self._records, key=login_sort_key)

    def _refresh_visible_logins(self):
        """根据当前页码和页大小生成可见账号列表。"""
        page_count = self.page_count()
        self._page_index = max(0, min(self._page_index, page_count - 1))
        start = self._page_index * self._page_size
        end = start + self._page_size
        self._visible_logins = self._all_logins[start:end]


class AccountListView(QListView):
    """带卡片内刷新按钮命中检测的列表视图。"""

    refresh_requested = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._card_delegate = None
        self._pressed_refresh_login = ""
        self._hover_refresh_login = ""
        self._busy_refresh_login = ""
        self.setMouseTracking(True)

    def set_card_delegate(self, delegate):
        self._card_delegate = delegate
        self._sync_delegate_state()

    def set_busy_refresh_login(self, login):
        self._busy_refresh_login = str(login or "")
        self._sync_delegate_state()
        self.viewport().update()

    def mouseMoveEvent(self, event):
        """鼠标悬停在刷新按钮上时切换手型光标和按钮 hover 状态。"""
        pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
        login = self._refresh_login_at(pos)
        if login and not self._is_refresh_busy(login):
            self.setCursor(Qt.PointingHandCursor)
            self._set_hover_refresh_login(login)
        else:
            self.unsetCursor()
            self._set_hover_refresh_login("")
        super().mouseMoveEvent(event)

    def leaveEvent(self, event):
        self.unsetCursor()
        self._set_hover_refresh_login("")
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            login = self._refresh_login_at(pos)
            if login:
                if not self._is_refresh_busy(login):
                    self._pressed_refresh_login = login
                    self._sync_delegate_state()
                    self.viewport().update(self.visualRect(self.indexAt(pos)))
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        """鼠标在同一个刷新按钮按下并释放时，才触发单账号刷新。"""
        if event.button() == Qt.LeftButton and self._pressed_refresh_login:
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            login = self._refresh_login_at(pos)
            pressed_login = self._pressed_refresh_login
            self._pressed_refresh_login = ""
            self._sync_delegate_state()
            self.viewport().update()
            if login == pressed_login and not self._is_refresh_busy(login):
                self.refresh_requested.emit(login)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def _refresh_login_at(self, point):
        """判断坐标是否落在某张卡片的刷新按钮上，返回对应 login。"""
        if not self._card_delegate:
            return ""
        index = self.indexAt(point)
        if not index.isValid():
            return ""
        if not self._card_delegate.is_refresh_point(self.visualRect(index), point):
            return ""
        model = self.model()
        if not hasattr(model, "get_login"):
            return ""
        return str(model.get_login(index.row()) or "")

    def _set_hover_refresh_login(self, login):
        login = str(login or "")
        if login == self._hover_refresh_login:
            return
        old_login = self._hover_refresh_login
        self._hover_refresh_login = login
        self._sync_delegate_state()
        self._update_login(old_login)
        self._update_login(login)

    def _update_login(self, login):
        if not login or not hasattr(self.model(), "get_login"):
            return
        for row in range(self.model().rowCount()):
            if self.model().get_login(row) == login:
                self.viewport().update(self.visualRect(self.model().index(row, 0)))
                return

    def _is_refresh_busy(self, login):
        return self._busy_refresh_login in ("*", str(login or ""))

    def _sync_delegate_state(self):
        if not self._card_delegate:
            return
        self._card_delegate.set_refresh_state(
            hover_login=self._hover_refresh_login,
            pressed_login=self._pressed_refresh_login,
            busy_login=self._busy_refresh_login,
        )


class AccountCardDelegate(QStyledItemDelegate):
    """账号卡片绘制器。

    卡片保持“两行字段”的旧版风格：上行是账号/资金/净值等核心信息，下行是
    持仓、价格、风险价格、更新时间和状态。字段宽度使用权重分配，避免左右滚动。
    """

    DEFAULT_CARD_HEIGHT = 150
    MIN_CARD_HEIGHT = 146

    TOP_FIELDS = [
        ("login", 0.90),
        ("name", 1.05),
        ("deposit", 1.05),
        ("withdrawal", 1.15),
        ("equity", 1.05),
        ("closed_profit", 1.10),
        ("profit", 1.10),
    ]
    BOTTOM_FIELDS = [
        ("position_counts", 0.85),
        ("buy_lots", 1.10),
        ("net_lots", 0.65),
        ("swap", 0.85),
        ("current_price", 0.80),
        ("equity_zero_price", 0.90),
        ("loss_zero_price", 0.90),
        ("today_closed_profit", 0.90),
        ("update_time", 1.55),
        ("status", 0.60),
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.columns_by_key = {column.key: column for column in COLUMNS}
        self._card_height = self.DEFAULT_CARD_HEIGHT
        self._refresh_hover_login = ""
        self._refresh_pressed_login = ""
        self._refresh_busy_login = ""

    @property
    def card_height(self):
        return self._card_height

    def set_card_height(self, height):
        """根据窗口高度动态调整卡片高度，但不低于可读最小值。"""
        bounded = max(self.MIN_CARD_HEIGHT, int(height))
        if bounded == self._card_height:
            return False
        self._card_height = bounded
        return True

    def sizeHint(self, option, index):
        return QSize(max(900, option.rect.width()), self._card_height)

    @staticmethod
    def refresh_rect(card_rect):
        """返回卡片右上角刷新按钮区域。"""
        return QRect(card_rect.right() - 86, card_rect.top() + 12, 68, 26)

    def is_refresh_point(self, visual_rect, point):
        card_rect = visual_rect.adjusted(8, 6, -8, -6)
        return self.refresh_rect(card_rect).contains(point)

    def set_refresh_state(self, hover_login="", pressed_login="", busy_login=""):
        self._refresh_hover_login = str(hover_login or "")
        self._refresh_pressed_login = str(pressed_login or "")
        self._refresh_busy_login = str(busy_login or "")

    def paint(self, painter, option, index):
        """绘制整张账号卡片。"""
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing, True)
        record = index.data(ACCOUNT_RECORD_ROLE) or {}

        card_rect = option.rect.adjusted(8, 6, -8, -6)
        bg_color = QColor(CLR_CARD_A if index.row() % 2 == 0 else CLR_CARD_B)
        if option.state & QStyle.State_Selected:
            bg_color = QColor("#1b2b4d")

        border_color = QColor("#2b3146")
        if option.state & QStyle.State_Selected:
            border_color = QColor("#3b82f6")
        painter.setPen(QPen(border_color, 1))
        painter.setBrush(bg_color)
        painter.drawRoundedRect(card_rect, 8, 8)

        compact = card_rect.width() < 1900
        title_font = QFont("Microsoft YaHei", 8 if compact else 9)
        value_font = QFont("Roboto Mono", 12 if compact else 13)
        value_font.setBold(False)
        strong_font = QFont("Microsoft YaHei", 13 if compact else 14)
        strong_font.setBold(True)

        top_rect = QRect(
            card_rect.left() + 14,
            card_rect.top() + 10,
            card_rect.width() - 102,
            54,
        )
        bottom_rect = QRect(
            card_rect.left() + 14,
            card_rect.top() + 78,
            card_rect.width() - 28,
            58,
        )

        self._paint_field_row(
            painter,
            top_rect,
            self.TOP_FIELDS,
            record,
            title_font,
            value_font,
            strong_keys={"login", "name"},
            strong_font=strong_font,
        )

        painter.setPen(QPen(QColor(CLR_GRID), 1))
        painter.drawLine(
            card_rect.left() + 14,
            card_rect.top() + 70,
            card_rect.right() - 14,
            card_rect.top() + 70,
        )

        self._paint_field_row(
            painter,
            bottom_rect,
            self.BOTTOM_FIELDS,
            record,
            title_font,
            value_font,
            strong_keys={"position_counts", "net_lots", "status"},
            strong_font=strong_font,
        )

        login = str(record.get("login", "") or "")
        refresh_busy = self._is_refresh_busy(login)
        refresh_pressed = (
            bool(login)
            and login == self._refresh_pressed_login
            and not refresh_busy
        )
        refresh_hover = (
            bool(login)
            and login == self._refresh_hover_login
            and not refresh_busy
        )
        refresh = self.refresh_rect(card_rect)
        if refresh_busy:
            button_bg = QColor("#171a29")
            button_border = QColor("#252a3a")
            button_text = QColor(CLR_MUTED)
            button_label = "同步中"
        elif refresh_pressed:
            button_bg = QColor("#1d4ed8")
            button_border = QColor("#3b82f6")
            button_text = QColor("#ffffff")
            button_label = "刷新"
        elif refresh_hover:
            button_bg = QColor("#273149")
            button_border = QColor("#3b82f6")
            button_text = QColor("#60a5fa")
            button_label = "刷新"
        else:
            button_bg = QColor("#20263a")
            button_border = QColor("#2b3146")
            button_text = QColor(CLR_ACCENT)
            button_label = "刷新"

        painter.setPen(QPen(button_border, 1))
        painter.setBrush(button_bg)
        painter.drawRoundedRect(refresh, 7, 7)
        painter.setPen(button_text)
        painter.setFont(QFont("Microsoft YaHei", 8 if refresh_busy else 9, QFont.Bold))
        painter.drawText(refresh, Qt.AlignCenter, button_label)
        painter.restore()

    def _is_refresh_busy(self, login):
        return self._refresh_busy_login in ("*", str(login or ""))

    def _paint_field_row(
        self,
        painter,
        row_rect,
        fields,
        record,
        title_font,
        value_font,
        strong_keys=None,
        strong_font=None,
    ):
        strong_keys = strong_keys or set()
        total_weight = sum(weight for _key, weight in fields)
        left = row_rect.left()
        remaining_width = row_rect.width()

        for offset, (key, weight) in enumerate(fields):
            if offset == len(fields) - 1:
                width = remaining_width
            else:
                width = max(58, int(row_rect.width() * weight / total_weight))
                remaining_width -= width

            field_rect = QRect(left, row_rect.top(), width, row_rect.height())
            self._paint_field(
                painter,
                field_rect,
                key,
                record,
                title_font,
                strong_font if key in strong_keys else value_font,
            )
            left += width

    def _paint_field(self, painter, rect, key, record, title_font, value_font):
        column = self.columns_by_key.get(key)
        if not column:
            return

        title_rect = QRect(rect.left() + 2, rect.top(), rect.width() - 6, 20)
        value_rect = QRect(rect.left() + 2, rect.top() + 22, rect.width() - 6, 30)
        painter.setFont(title_font)
        painter.setPen(QColor(CLR_TITLE))
        self._draw_fitted_text(
            painter,
            title_rect,
            column.title,
            title_font,
            Qt.AlignLeft | Qt.AlignVCenter,
            min_point_size=7,
        )

        painter.setFont(value_font)
        painter.setPen(QColor(column.color(record)))
        value = column.formatter(record)
        self._draw_fitted_text(
            painter,
            value_rect,
            value,
            value_font,
            Qt.AlignLeft | Qt.AlignVCenter,
            min_point_size=8,
        )

    def _draw_fitted_text(self, painter, rect, text, base_font, alignment, min_point_size):
        text = str(text)
        font = QFont(base_font)
        painter.setFont(font)
        while (
            font.pointSize() > min_point_size
            and painter.fontMetrics().horizontalAdvance(text) > rect.width()
        ):
            font.setPointSize(font.pointSize() - 1)
            painter.setFont(font)
        painter.setFont(font)
        painter.drawText(rect, alignment, text)
