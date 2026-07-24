# -*- coding: utf-8 -*-
"""宏观日历缓存读写和清理。

缓存文件用于两个目的：
1. 应用启动时先显示上次结果，避免网络慢时首页空白。
2. 刷新后把旧 upcoming 中已经过时的事件迁移到 recent。
"""
import json
import os
import time

from account_cache import atomic_save_json
from app_logging import logger
from mt5_monitor.config import (
    MACRO_CACHE_FILE,
    MACRO_CACHE_RETENTION_DAYS,
    MACRO_EVENT_RECENT_LIMIT,
    MACRO_EVENT_UPCOMING_LIMIT,
)


def default_macro_cache():
    """返回宏观日历缓存的完整默认结构。"""
    return {
        "ok": False,
        "cached": False,
        "last_refresh_time": "",
        "next_refresh_time": "",
        "message": "",
        "upcoming": [],
        "recent": [],
    }


def load_macro_cache(path=MACRO_CACHE_FILE):
    """读取缓存文件，并自动补齐缺失字段。"""
    try:
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8-sig") as handle:
                data = json.load(handle)
            if isinstance(data, dict):
                result = default_macro_cache()
                result.update(data)
                result["upcoming"] = list(result.get("upcoming") or [])
                result["recent"] = list(result.get("recent") or [])
                return _cleanup_macro_cache(result)
    except (OSError, TypeError, json.JSONDecodeError) as exc:
        logger.exception("Error loading macro cache: %s", exc)
    return default_macro_cache()


def save_macro_cache(data, path=MACRO_CACHE_FILE):
    """保存缓存前先做一次清理，避免文件无限增长。"""
    payload = default_macro_cache()
    if isinstance(data, dict):
        payload.update(data)
    payload = _cleanup_macro_cache(payload)
    atomic_save_json(path, payload, logger=logger)


def _cleanup_macro_cache(data):
    """清理过期事件并限制列表长度。"""
    cutoff = int(time.time()) - MACRO_CACHE_RETENTION_DAYS * 86400
    data["message"] = ""

    def clean_events(events, limit=None, keep_latest=False):
        """清理单个事件列表。

        upcoming 按时间正序保留最早的若干条；recent 按时间倒序保留最新的若干条。
        """
        cleaned = []
        for event in events or []:
            if not isinstance(event, dict):
                continue
            try:
                timestamp = int(event.get("timestamp", 0) or 0)
            except (TypeError, ValueError):
                timestamp = 0
            if timestamp and timestamp < cutoff:
                continue
            cleaned.append(dict(event))
        cleaned.sort(key=lambda item: int(item.get("timestamp", 0) or 0))
        if limit:
            cleaned = cleaned[-limit:] if keep_latest else cleaned[:limit]
        if keep_latest:
            cleaned.reverse()
        return cleaned

    data["upcoming"] = clean_events(
        data.get("upcoming"),
        limit=MACRO_EVENT_UPCOMING_LIMIT,
    )
    data["recent"] = clean_events(
        data.get("recent"),
        limit=MACRO_EVENT_RECENT_LIMIT,
        keep_latest=True,
    )
    return data
