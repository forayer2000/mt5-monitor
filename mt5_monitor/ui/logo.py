# -*- coding: utf-8 -*-
"""默认 Logo 绘制。

使用代码绘制而不是依赖图片，确保打包后即使外部资源路径异常，标题栏仍能显示
一个和深色主题一致的监控图标。
"""
from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QWidget


class GoldLogo(QWidget):
    """小尺寸柱状图风格 Logo。"""

    def __init__(self, size=28, parent=None):
        super().__init__(parent)
        self._size = int(size)
        self.setFixedSize(self._size, self._size)

    def sizeHint(self):
        return QSize(self._size, self._size)

    def paintEvent(self, event):
        """绘制深色底、金色/绿色柱和基线。"""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)

        rect = self.rect().adjusted(1, 1, -1, -1)
        painter.setPen(QPen(QColor("#2b3146"), 1))
        painter.setBrush(QColor("#151a27"))
        painter.drawRoundedRect(rect, 7, 7)

        gold = QColor("#ffd400")
        green = QColor("#00d889")
        muted = QColor("#64748b")

        width = max(2, self._size // 8)
        gap = max(2, self._size // 10)
        base_y = rect.bottom() - self._size // 5
        left = rect.left() + self._size // 4

        bars = [
            (left, self._size // 3, green),
            (left + width + gap, self._size // 2, gold),
            (left + (width + gap) * 2, self._size // 4, green),
        ]
        painter.setPen(Qt.NoPen)
        for x, height, color in bars:
            painter.setBrush(color)
            painter.drawRoundedRect(
                x,
                base_y - height,
                width,
                height,
                width / 2,
                width / 2,
            )

        painter.setPen(QPen(muted, 1))
        painter.drawLine(
            rect.left() + self._size // 5,
            base_y,
            rect.right() - self._size // 5,
            base_y,
        )
