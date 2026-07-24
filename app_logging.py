# -*- coding: utf-8 -*-
"""应用日志初始化。

客户现场排查依赖日志文件，所以日志必须在 exe 打开后尽早初始化。每天只保留
当天日志，旧日期日志会自动删除，避免客户目录长期膨胀。
"""
import datetime
import logging
import os
import sys


logger = logging.getLogger("MT5Monitor")
CURRENT_LOG_FILE = None


class FlushFileHandler(logging.FileHandler):
    """每条日志写入后立即 flush/fsync，降低崩溃时日志丢失概率。"""

    def emit(self, record):
        super().emit(record)
        try:
            self.flush()
            os.fsync(self.stream.fileno())
        except OSError:
            pass


def get_app_base_dir():
    """返回运行目录：源码运行时为项目根，打包后为 exe 所在目录。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def setup_app_logging(
    app_version,
    log_dir_name="logs",
    log_file_prefix="MT5_Monitor",
):
    """初始化日志文件，并清理非当天日志。"""
    global CURRENT_LOG_FILE

    base_dir = get_app_base_dir()
    log_dir = os.path.join(base_dir, log_dir_name)
    os.makedirs(log_dir, exist_ok=True)

    today = datetime.datetime.now().strftime("%Y%m%d")
    today_filename = f"{log_file_prefix}_{today}.log"
    for filename in os.listdir(log_dir):
        if (
            filename.startswith(f"{log_file_prefix}_")
            and filename.endswith(".log")
            and filename != today_filename
        ):
            try:
                os.remove(os.path.join(log_dir, filename))
            except OSError:
                pass

    CURRENT_LOG_FILE = os.path.join(log_dir, today_filename)
    root_logger = logging.getLogger()
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)

    log_handler = FlushFileHandler(
        CURRENT_LOG_FILE, mode="a", encoding="utf-8"
    )
    log_handler.setFormatter(logging.Formatter(
        "%(asctime)s.%(msecs)03d [%(levelname)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    ))
    root_logger.setLevel(logging.INFO)
    root_logger.addHandler(log_handler)

    logger.info("Application logging initialized. version=%s", app_version)
    logger.info("Log file: %s", CURRENT_LOG_FILE)
    return CURRENT_LOG_FILE
