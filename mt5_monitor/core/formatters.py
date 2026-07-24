# -*- coding: utf-8 -*-
"""UI 格式化和颜色常量。"""
from mt5_monitor.config import (
    STATUS_AUTH_COOLDOWN,
    STATUS_PASSWORD_INVALID,
    STATUS_PENDING,
    STATUS_READ_FAILED,
    STATUS_SUCCESS,
    STATUS_SYNCING,
    STATUS_TERMINAL_NOT_READY,
)

CLR_BG = "#0f1117"
CLR_CARD_A = "#171a29"
CLR_CARD_B = "#10131d"
CLR_GRID = "#252a3a"
CLR_TITLE = "#7a8599"
CLR_VALUE = "#e2e8f0"
CLR_GREEN = "#00d889"
CLR_RED = "#ff4778"
CLR_GOLD = "#ffd400"
CLR_MUTED = "#64748b"
CLR_ACCENT = "#3b82f6"


def as_float(value, default=0.0):
    """安全转浮点数，避免空值/异常值影响 UI。"""
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return default


def format_money(value, sign=False):
    number = as_float(value)
    prefix = "+" if sign and number >= 0 else ""
    return f"{prefix}{number:,.2f}"


def format_lots(value):
    return f"{as_float(value):.2f}"


def format_price(value):
    number = as_float(value)
    if number <= 0:
        return "---"
    return f"{number:.5f}" if number < 50 else f"{number:.2f}"


def format_zero_price(record, key):
    """格式化风险价格，同时把不可计算原因转成中文短文案。"""
    status = record.get(f"{key}_status", "")
    if status == "ok":
        return format_price(record.get(key))
    if status == "no_loss":
        return "无浮亏"
    if status == "multi_symbol":
        return "多品种"
    if status == "flat":
        return "对锁"
    if status == "unreachable":
        return "不可达"
    return "---"


def status_color(status):
    """账号状态到颜色的映射。"""
    if status in (STATUS_SUCCESS, "同步成功"):
        return CLR_GREEN
    if status == STATUS_SYNCING:
        return CLR_GOLD
    if status in (STATUS_PENDING, STATUS_AUTH_COOLDOWN, "等待更新", "授权失败冷却中"):
        return CLR_MUTED
    if status in (
        STATUS_READ_FAILED,
        STATUS_PASSWORD_INVALID,
        STATUS_TERMINAL_NOT_READY,
        "读取数据失败",
        "终端接口未就绪",
    ):
        return CLR_RED
    return CLR_VALUE


def signed_color(value):
    """正数绿色、负数红色、零值弱色。"""
    number = as_float(value)
    if number > 0:
        return CLR_GREEN
    if number < 0:
        return CLR_RED
    return CLR_MUTED
