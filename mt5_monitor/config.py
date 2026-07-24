# -*- coding: utf-8 -*-
"""应用全局配置。

这里集中放“产品级默认值”和“稳定性参数”。业务代码尽量引用这些常量，而不是
在各模块里散落魔法数字，方便后续针对客户机器性能、网络环境和 MT5 稳定性做调参。
"""
import datetime

# 客户端版本号。当前用户要求本次注释改动不改变版本号。
APP_VERSION = "v26070315"

# 主账号缓存、宏观日历缓存和用户设置文件名。发布包不内置账号缓存。
CACHE_FILE = "data_cache.json"
MACRO_CACHE_FILE = "macro_events_cache.json"
SETTINGS_FILE = "settings.json"
LOG_DIR_NAME = "logs"
LOG_FILE_PREFIX = "MT5_Monitor"
APP_MUTEX_NAME = "Local\\MT5MultiMonitorApp"
ERROR_ALREADY_EXISTS = 183

DEFAULT_REFRESH_MINUTES = 30
MIN_REFRESH_MINUTES = 1
MAX_REFRESH_MINUTES = 1440

DEFAULT_AUTO_PAGE_ENABLED = False
DEFAULT_AUTO_PAGE_SECONDS = 10
MIN_AUTO_PAGE_SECONDS = 2
MAX_AUTO_PAGE_SECONDS = 300

DEFAULT_MACRO_CALENDAR_VISIBLE = True
# 宏观日历只看未来 14 天，避免首页塞入过远、对交易决策价值较低的事件。
MACRO_EVENT_LOOKAHEAD_DAYS = 14
# 已发生事件只显示最近 2 条，作为刚过去事件的提醒，不做历史归档。
MACRO_EVENT_RECENT_LIMIT = 2
# 未来事件最多显示 24 条；实际数量取决于 14 天窗口内命中的高相关事件。
MACRO_EVENT_UPCOMING_LIMIT = 24
MACRO_CACHE_RETENTION_DAYS = 30
# 宏观日历自动刷新间隔。1 小时一次兼顾数据时效和客户端网络/CPU 开销。
MACRO_REFRESH_INTERVAL_MINUTES = 60
MACRO_REQUEST_TIMEOUT_SECONDS = 8

# MT5 历史接口使用 UTC 时间，避免服务器/本地时区差异造成跨日误差。
MT5_HISTORY_TIMEZONE = datetime.timezone.utc

# 账号切换后等待终端真正就绪的短轮询参数。
LOGIN_READY_TIMEOUT_SECONDS = 1.8
LOGIN_READY_POLL_SECONDS = 0.15
# 持仓读取做固定小次数取样，取最可信样本，避免刚切账号时读到半加载状态。
POSITION_SAMPLE_COUNT = 3
POSITION_SAMPLE_DELAY_SECONDS = 0.2

# 今日历史读取做少量采样和 7 天 warmup，兼顾准确性与资源消耗。
TODAY_HISTORY_SAMPLE_COUNT = 3
TODAY_HISTORY_STABLE_SAMPLE_LIMIT = 2
TODAY_HISTORY_SAMPLE_DELAY_SECONDS = 0.5
TODAY_HISTORY_WARMUP_DAYS = 7

AUTH_FAILURE_COOLDOWN_SECONDS = 5 * 60

STATUS_PENDING = "待更新"
STATUS_SYNCING = "同步中"
STATUS_SUCCESS = "成功"
STATUS_READ_FAILED = "读取失败"
STATUS_PASSWORD_INVALID = "授权失败"
STATUS_AUTH_COOLDOWN = "授权冷却"
STATUS_TERMINAL_NOT_READY = "终端未就绪"

VISIBLE_ACCOUNT_STATUSES = {
    STATUS_SYNCING,
    STATUS_SUCCESS,
    STATUS_READ_FAILED,
    STATUS_PASSWORD_INVALID,
    STATUS_AUTH_COOLDOWN,
    STATUS_TERMINAL_NOT_READY,
    "同步成功",
    "读取数据失败",
    "授权失败冷却中",
    "终端接口未就绪",
}
