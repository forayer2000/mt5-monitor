# -*- coding: utf-8 -*-
"""应用 ico 路径和 QIcon 缓存。"""
import sys
from functools import lru_cache
from pathlib import Path

from PySide6.QtGui import QIcon


def _asset_path(filename):
    """兼容源码运行和 PyInstaller 打包后的资源路径。"""
    bundle_dir = getattr(sys, "_MEIPASS", "")
    candidates = []
    if bundle_dir:
        candidates.append(Path(bundle_dir) / "mt5_monitor" / "assets" / filename)
    candidates.append(Path(__file__).resolve().parents[1] / "assets" / filename)

    for path in candidates:
        if path.exists():
            return str(path)
    return str(candidates[-1])


def get_app_icon_path():
    """返回 app_icon.ico 的实际路径。"""
    return _asset_path("app_icon.ico")


@lru_cache(maxsize=1)
def get_app_icon():
    """缓存 QIcon，避免多处重复加载 ico 文件。"""
    return QIcon(get_app_icon_path())
