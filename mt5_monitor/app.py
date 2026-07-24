# -*- coding: utf-8 -*-
"""应用入口。

入口只做启动级工作：初始化日志、切换工作目录、创建单实例锁、设置 Windows
AppUserModelID 和启动 MainWindow。具体业务逻辑都在服务和 UI 模块中。
"""
import ctypes
import os
import sys

from PySide6.QtWidgets import QApplication

from app_logging import get_app_base_dir, logger, setup_app_logging

from mt5_monitor.config import (
    APP_MUTEX_NAME,
    APP_VERSION,
    ERROR_ALREADY_EXISTS,
    LOG_DIR_NAME,
    LOG_FILE_PREFIX,
)
from mt5_monitor.ui.app_icon import get_app_icon
from mt5_monitor.ui.main_window import MainWindow


def acquire_single_instance_lock():
    """创建 Windows 互斥锁，避免客户重复打开多个客户端实例。"""
    if os.name != "nt":
        return None

    mutex_handle = ctypes.windll.kernel32.CreateMutexW(
        None, True, APP_MUTEX_NAME
    )
    if ctypes.windll.kernel32.GetLastError() == ERROR_ALREADY_EXISTS:
        ctypes.windll.user32.MessageBoxW(
            None,
            "MT5 多账户监控系统已经在运行。",
            "MT5 Monitor",
            0x40,
        )
        if mutex_handle:
            ctypes.windll.kernel32.CloseHandle(mutex_handle)
        sys.exit(0)
    return mutex_handle


def set_windows_app_id():
    """设置 Windows AppUserModelID，帮助任务栏正确合并图标和窗口。"""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            f"MT5.MultiMonitor.{APP_VERSION}"
        )
    except Exception as exc:
        logger.exception("Failed to set Windows AppUserModelID: %s", exc)


def main():
    """程序启动主函数。"""
    setup_app_logging(APP_VERSION, LOG_DIR_NAME, LOG_FILE_PREFIX)
    os.chdir(get_app_base_dir())
    lock_handle = acquire_single_instance_lock()
    logger.info("Application entry started. version=%s", APP_VERSION)

    set_windows_app_id()
    app = QApplication(sys.argv)
    app.setApplicationName("MT5 Monitor")
    app.setApplicationVersion(APP_VERSION)
    app.setWindowIcon(get_app_icon())
    window = MainWindow()
    window.showMaximized()
    exit_code = app.exec()

    if lock_handle and os.name == "nt":
        ctypes.windll.kernel32.CloseHandle(lock_handle)
    return exit_code
