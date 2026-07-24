# -*- coding: utf-8 -*-
"""账号字段定义。

卡片和表格都通过 COLUMNS 读取字段标题、格式化函数和颜色函数。这样新增字段时
只需要在这里声明一次，再由 UI 根据字段 key 绘制。
"""
from dataclasses import dataclass
from typing import Callable

from PySide6.QtCore import Qt

from mt5_monitor.core.formatters import (
    CLR_ACCENT,
    CLR_GOLD,
    CLR_GREEN,
    CLR_MUTED,
    CLR_RED,
    CLR_VALUE,
    format_lots,
    format_money,
    format_price,
    format_zero_price,
    signed_color,
    status_color,
)


@dataclass(frozen=True)
class ColumnSpec:
    """单个字段的展示配置。"""

    key: str
    title: str
    width: int
    formatter: Callable[[dict], str]
    color: Callable[[dict], str] = lambda _record: CLR_VALUE
    alignment: Qt.AlignmentFlag = Qt.AlignRight | Qt.AlignVCenter
    sortable: bool = True


def _value(key, default="---"):
    return lambda record: str(record.get(key, default))


def _money(key, sign=False):
    return lambda record: format_money(record.get(key), sign=sign)


def _price(key):
    return lambda record: format_price(record.get(key))


def _lots_pair(record):
    return f"{format_lots(record.get('buy_lots'))} / {format_lots(record.get('sell_lots'))}"


def _count_pair(record):
    return f"{int(record.get('buy_count', 0) or 0)} / {int(record.get('sell_count', 0) or 0)}"


def _net_lots(record):
    value = float(record.get("net_lots", 0.0) or 0.0)
    return f"{'+' if value > 0 else ''}{value:.2f}"


def _today_closed_profit(record):
    """今日平仓未成功加载时显示“未加载”，避免误认为真实 0。"""
    loaded = bool(record.get("today_closed_profit_loaded", False))
    if not loaded:
        return "未加载"
    return format_money(record.get("today_closed_profit"), sign=True)


def _zero_price(key):
    return lambda record: format_zero_price(record, key)


def _zero_price_color(record, key):
    """风险价格字段颜色。

    净值 0 价偏风险警示色，浮亏 0 价偏黄金色；不可计算状态显示弱色。
    """
    status = record.get(f"{key}_status")
    if status != "ok":
        if key == "loss_zero_price" and status == "no_loss":
            return CLR_GREEN
        return CLR_MUTED
    if key == "equity_zero_price":
        return CLR_RED
    if key == "loss_zero_price":
        return CLR_GOLD
    return CLR_VALUE


COLUMNS = [
    # refresh_action 是虚拟列，不来自账号数据；卡片 delegate 用它绘制右上角刷新按钮。
    ColumnSpec("login", "账号", 105, _value("login"), lambda _r: "#ffffff", Qt.AlignLeft | Qt.AlignVCenter),
    ColumnSpec("name", "姓名", 110, _value("name"), lambda _r: "#ffffff", Qt.AlignLeft | Qt.AlignVCenter),
    ColumnSpec("equity", "净值", 130, _money("equity"), lambda _r: CLR_GREEN),
    ColumnSpec("profit", "浮盈/亏", 130, _money("profit", sign=True), lambda r: signed_color(r.get("profit"))),
    ColumnSpec("current_price", "现价", 100, _price("current_price")),
    ColumnSpec("equity_zero_price", "净值0价", 120, _zero_price("equity_zero_price"), lambda r: _zero_price_color(r, "equity_zero_price")),
    ColumnSpec("loss_zero_price", "浮亏0价", 120, _zero_price("loss_zero_price"), lambda r: _zero_price_color(r, "loss_zero_price")),
    ColumnSpec("position_counts", "Buy/Sell(单)", 100, _count_pair, lambda r: CLR_GREEN if int(r.get("buy_count", 0) or 0) or int(r.get("sell_count", 0) or 0) else CLR_MUTED),
    ColumnSpec("buy_lots", "Buy/Sell(手)", 110, _lots_pair, lambda r: CLR_GREEN if float(r.get("buy_lots", 0.0) or 0.0) or float(r.get("sell_lots", 0.0) or 0.0) else CLR_MUTED),
    ColumnSpec("net_lots", "净手", 85, _net_lots, lambda r: signed_color(r.get("net_lots"))),
    ColumnSpec("swap", "库存费", 110, _money("swap"), lambda r: CLR_VALUE if float(r.get("swap", 0.0) or 0.0) >= 0 else CLR_RED),
    ColumnSpec("today_closed_profit", "今日平仓", 120, _today_closed_profit, lambda r: CLR_GOLD if bool(r.get("today_closed_profit_loaded", False)) and float(r.get("today_closed_profit", 0.0) or 0.0) >= 0 else (CLR_RED if bool(r.get("today_closed_profit_loaded", False)) else CLR_MUTED)),
    ColumnSpec("deposit", "入金", 120, _money("deposit")),
    ColumnSpec("withdrawal", "出金", 120, _money("withdrawal"), lambda r: CLR_RED if float(r.get("withdrawal", 0.0) or 0.0) > 0 else CLR_VALUE),
    ColumnSpec("closed_profit", "平仓利润", 125, _money("closed_profit", sign=True), lambda r: CLR_GOLD if float(r.get("closed_profit", 0.0) or 0.0) >= 0 else CLR_RED),
    ColumnSpec("update_time", "更新", 155, _value("update_time"), lambda _r: CLR_MUTED, Qt.AlignLeft | Qt.AlignVCenter),
    ColumnSpec("status", "状态", 110, _value("status"), lambda r: status_color(r.get("status"))),
    ColumnSpec("refresh_action", "操作", 70, lambda _r: "刷新", lambda _r: CLR_ACCENT, Qt.AlignCenter, sortable=False),
]
