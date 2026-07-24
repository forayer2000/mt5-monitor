# -*- coding: utf-8 -*-
"""用户设置读写。

settings.json 只保存用户偏好，不保存账号数据。所有数值在读写时都会归一化，
避免手动修改配置后出现负数、过大值或非法布尔值。
"""
import json
import os

from account_cache import atomic_save_json
from app_logging import logger

from mt5_monitor.config import (
    DEFAULT_AUTO_PAGE_ENABLED,
    DEFAULT_AUTO_PAGE_SECONDS,
    DEFAULT_MACRO_CALENDAR_VISIBLE,
    DEFAULT_REFRESH_MINUTES,
    MAX_AUTO_PAGE_SECONDS,
    MAX_REFRESH_MINUTES,
    MIN_AUTO_PAGE_SECONDS,
    MIN_REFRESH_MINUTES,
    SETTINGS_FILE,
)


def _clamp_int(value, default, minimum, maximum):
    """把整数设置限制在允许范围内。"""
    try:
        number = int(value)
    except (TypeError, ValueError):
        return default
    return min(max(number, minimum), maximum)


def _bool(value, default=False):
    """宽松解析布尔值，兼容 true/false、1/0、yes/no 等写法。"""
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in {"1", "true", "yes", "on"}:
            return True
        if lowered in {"0", "false", "no", "off"}:
            return False
    if value is None:
        return default
    return bool(value)


def _normalize_settings(settings):
    """补齐缺失设置，并把非法值恢复到安全范围。"""
    settings = settings if isinstance(settings, dict) else {}
    return {
        "auto_refresh_minutes": _clamp_int(
            settings.get("auto_refresh_minutes"),
            DEFAULT_REFRESH_MINUTES,
            MIN_REFRESH_MINUTES,
            MAX_REFRESH_MINUTES,
        ),
        "auto_page_enabled": _bool(
            settings.get("auto_page_enabled"),
            DEFAULT_AUTO_PAGE_ENABLED,
        ),
        "auto_page_seconds": _clamp_int(
            settings.get("auto_page_seconds"),
            DEFAULT_AUTO_PAGE_SECONDS,
            MIN_AUTO_PAGE_SECONDS,
            MAX_AUTO_PAGE_SECONDS,
        ),
        "macro_calendar_visible": _bool(
            settings.get("macro_calendar_visible"),
            DEFAULT_MACRO_CALENDAR_VISIBLE,
        ),
    }


def load_settings(path=SETTINGS_FILE):
    """读取用户设置。"""
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8-sig") as handle:
                settings = json.load(handle)
                if isinstance(settings, dict):
                    return _normalize_settings(settings)
    except (OSError, TypeError, json.JSONDecodeError) as exc:
        logger.exception("Error loading settings: %s", exc)

    return _normalize_settings({})


def save_settings(settings, path=SETTINGS_FILE):
    """合并并保存用户设置。"""
    existing = {}
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8-sig") as handle:
                loaded = json.load(handle)
                if isinstance(loaded, dict):
                    existing = loaded
    except (OSError, TypeError, json.JSONDecodeError) as exc:
        logger.exception("Error reading existing settings before save: %s", exc)

    existing.update(settings or {})
    payload = _normalize_settings(existing)
    atomic_save_json(path, payload, logger=logger)
