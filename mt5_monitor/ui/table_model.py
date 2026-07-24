# -*- coding: utf-8 -*-
"""备用表格模型。

当前首页主要使用卡片列表；这个模型保留给未来切回表格视图或调试导出字段时使用。
"""
from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtGui import QBrush, QColor

from account_cache import login_sort_key

from mt5_monitor.core.columns import COLUMNS


class AccountTableModel(QAbstractTableModel):
    """基于 COLUMNS 的账号表格模型。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._records = {}
        self._logins = []

    def rowCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        return len(self._logins)

    def columnCount(self, parent=QModelIndex()):
        if parent.isValid():
            return 0
        return len(COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if role != Qt.DisplayRole:
            return None
        if orientation == Qt.Horizontal and 0 <= section < len(COLUMNS):
            return COLUMNS[section].title
        if orientation == Qt.Vertical:
            return str(section + 1)
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        if index.row() >= len(self._logins) or index.column() >= len(COLUMNS):
            return None

        login = self._logins[index.row()]
        record = self._records.get(login, {})
        column = COLUMNS[index.column()]

        if role == Qt.DisplayRole:
            return column.formatter(record)
        if role == Qt.ForegroundRole:
            return QBrush(QColor(column.color(record)))
        if role == Qt.TextAlignmentRole:
            return column.alignment
        if role == Qt.UserRole:
            return record
        return None

    def flags(self, index):
        flags = super().flags(index)
        if index.isValid():
            flags |= Qt.ItemIsSelectable | Qt.ItemIsEnabled
        return flags

    def upsert(self, record):
        """插入或更新一条账号记录，并只刷新变化行。"""
        login = str(record.get("login", "")).strip()
        if not login:
            return

        if login not in self._records:
            insert_at = 0
            while (
                insert_at < len(self._logins)
                and login_sort_key(self._logins[insert_at]) <= login_sort_key(login)
            ):
                insert_at += 1
            self.beginInsertRows(QModelIndex(), insert_at, insert_at)
            self._logins.insert(insert_at, login)
            self._records[login] = dict(record)
            self.endInsertRows()
            return

        row = self._logins.index(login)
        previous = self._records.get(login, {})
        self._records[login] = dict(record)
        if previous != record:
            left = self.index(row, 0)
            right = self.index(row, len(COLUMNS) - 1)
            self.dataChanged.emit(
                left,
                right,
                [Qt.DisplayRole, Qt.ForegroundRole, Qt.UserRole],
            )

    def load_records(self, records):
        self.beginResetModel()
        self._records = {
            str(record.get("login")): dict(record)
            for record in records
            if record.get("login") is not None
        }
        self._logins = sorted(self._records, key=login_sort_key)
        self.endResetModel()

    def get_record(self, row):
        if 0 <= row < len(self._logins):
            return self._records.get(self._logins[row], {})
        return {}

    def get_login(self, row):
        record = self.get_record(row)
        return str(record.get("login", "")) if record else ""

    def all_records(self):
        return [self._records[login] for login in self._logins]

    def column_key(self, column_index):
        if 0 <= column_index < len(COLUMNS):
            return COLUMNS[column_index].key
        return ""
