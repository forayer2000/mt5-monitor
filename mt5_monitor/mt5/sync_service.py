# -*- coding: utf-8 -*-
"""MT5 多账号同步服务。

UI 不直接调用 MetaTrader5 API，而是通过本模块统一完成：

- 发现本机已登录/有缓存的账号。
- 按终端 exe 分组，逐个账号登录读取数据。
- 读取实时持仓、余额、净值、浮盈浮亏。
- 调用 HistoryCalculator 计算历史累计和今日平仓。
- 失败时保留旧缓存，避免 UI 因某次读取失败变成空值。

MT5 Python API 是进程级连接，不能同时连接多个终端。因此这里按 exe 串行
initialize/login/shutdown，这是稳定性优先的设计。
"""
import datetime
import time
from dataclasses import dataclass
from typing import Callable, Optional

# MetaTrader5 initializes NumPy's C API at import time; keep the import explicit
# so PyInstaller includes the core runtime.
import numpy  # noqa: F401
import MetaTrader5 as mt5

from account_cache import atomic_save_json, load_cache_file, login_sort_key
from app_logging import logger
from mt5_discovery import AccountDiscoveryService

from mt5_monitor.config import (
    AUTH_FAILURE_COOLDOWN_SECONDS,
    CACHE_FILE,
    LOGIN_READY_POLL_SECONDS,
    LOGIN_READY_TIMEOUT_SECONDS,
    POSITION_SAMPLE_COUNT,
    POSITION_SAMPLE_DELAY_SECONDS,
    STATUS_AUTH_COOLDOWN,
    STATUS_PASSWORD_INVALID,
    STATUS_PENDING,
    STATUS_SUCCESS,
    STATUS_SYNCING,
    STATUS_TERMINAL_NOT_READY,
)
from mt5_monitor.core.price_metrics import calculate_position_metrics
from mt5_monitor.mt5.history import HistoryCalculator


@dataclass
class SyncCallbacks:
    """同步过程回调。

    后台线程不能直接操作 Qt 控件，所以通过这些回调把状态和账号记录交给 UI
    线程的 bridge signal。
    """

    on_status: Callable[[str], None] = lambda _text: None
    on_account: Callable[[dict], None] = lambda _record: None
    on_finished: Callable[[dict], None] = lambda _result: None


class MT5SyncService:
    """MT5 数据同步主服务。"""

    def __init__(self, cache_file=CACHE_FILE):
        self.cache_file = cache_file
        self.accounts_data = load_cache_file(cache_file, logger=logger)
        self.discovery_service = AccountDiscoveryService(logger=logger)
        self.auth_failure_cooldowns = {}
        self.contract_size_cache = {}

    def load_accounts(self):
        self.accounts_data = load_cache_file(self.cache_file, logger=logger)
        return self.accounts_data

    def save_cache(self):
        atomic_save_json(self.cache_file, self.accounts_data, logger=logger)

    def all_accounts(self):
        return [
            self.accounts_data[login]
            for login in sorted(self.accounts_data, key=login_sort_key)
        ]

    def make_preserved_account_record(self, login_str, status):
        """基于旧缓存生成一条“保留数据”的账号记录。

        当账号授权失败、终端未就绪、历史接口失败时，不能把历史值直接清零；
        保留旧值并更新状态，能让用户区分“数据暂时没读到”和“账号真实为 0”。
        """
        prev = self.accounts_data.get(login_str, {})
        return {
            "login": login_str,
            "server": prev.get("server", ""),
            "exe_path": prev.get("exe_path", ""),
            "name": prev.get("name", "---"),
            "deposit": prev.get("deposit", 0.0),
            "withdrawal": prev.get("withdrawal", 0.0),
            "balance": prev.get("balance", 0.0),
            "closed_profit": prev.get("closed_profit", 0.0),
            "swap_total": prev.get("swap_total", 0.0),
            "commission_total": prev.get("commission_total", 0.0),
            "today_closed_profit": prev.get("today_closed_profit", 0.0),
            "today_closed_profit_loaded": prev.get(
                "today_closed_profit_loaded",
                prev.get("today_closed_profit", 0.0) != 0.0,
            ),
            "today_history_deals_count": prev.get("today_history_deals_count", 0),
            "today_closed_deals_count": prev.get("today_closed_deals_count", 0),
            "today_history_status": prev.get("today_history_status", ""),
            "today_history_warmup_days": prev.get("today_history_warmup_days", 0),
            "today_history_warmup_deals_count": prev.get(
                "today_history_warmup_deals_count", 0
            ),
            "today_history_warmup_orders_count": prev.get(
                "today_history_warmup_orders_count", 0
            ),
            "today_history_source": prev.get("today_history_source", ""),
            "today_history_warmup_7d_deals_count": prev.get(
                "today_history_warmup_7d_deals_count", 0
            ),
            "today_history_warmup_7d_orders_count": prev.get(
                "today_history_warmup_7d_orders_count", 0
            ),
            "swap": prev.get("swap", 0.0),
            "equity": prev.get("equity", 0.0),
            "profit": prev.get("profit", 0.0),
            "buy_lots": prev.get("buy_lots", 0.0),
            "sell_lots": prev.get("sell_lots", 0.0),
            "buy_count": prev.get("buy_count", 0),
            "sell_count": prev.get("sell_count", 0),
            "net_lots": prev.get("net_lots", 0.0),
            "current_price": prev.get("current_price", 0.0),
            "risk_symbol": prev.get("risk_symbol", ""),
            "profit_per_price": prev.get("profit_per_price", 0.0),
            "equity_zero_price": prev.get("equity_zero_price", 0.0),
            "equity_zero_price_status": prev.get(
                "equity_zero_price_status", "unavailable"
            ),
            "loss_zero_price": prev.get(
                "loss_zero_price", prev.get("profit_zero_price", 0.0)
            ),
            "loss_zero_price_status": prev.get(
                "loss_zero_price_status",
                prev.get("profit_zero_price_status", "unavailable"),
            ),
            "history_checkpoint": prev.get("history_checkpoint", {}),
            "history_stats_mode": prev.get("history_stats_mode", ""),
            "history_loaded": prev.get("history_loaded", False),
            "cash_flow_records": list(prev.get("cash_flow_records", [])),
            "update_time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "status": status,
        }

    def is_auth_cooldown_active(self, login_str):
        """判断账号是否处于授权失败冷却期。"""
        expires_at = self.auth_failure_cooldowns.get(login_str)
        if not expires_at:
            return False
        if expires_at <= time.time():
            self.auth_failure_cooldowns.pop(login_str, None)
            return False
        return True

    def set_auth_failure_cooldown(self, login_str):
        """记录授权失败冷却，避免自动刷新反复触发失败登录。"""
        self.auth_failure_cooldowns[login_str] = (
            time.time() + AUTH_FAILURE_COOLDOWN_SECONDS
        )

    def clear_auth_failure_cooldown(self, login_str):
        """账号读取成功后清除冷却。"""
        self.auth_failure_cooldowns.pop(login_str, None)

    @staticmethod
    def wait_for_account_ready(login):
        """等待 MT5 账号切换真正完成。

        mt5.login() 返回成功不代表 account_info/terminal_info 已经同步到目标账号。
        这里短时间轮询，确认 login 一致且终端 connected 后再读取数据。
        """
        deadline = time.time() + LOGIN_READY_TIMEOUT_SECONDS
        while time.time() < deadline:
            acc_info = mt5.account_info()
            terminal_info = mt5.terminal_info()
            if (
                acc_info
                and acc_info.login == login
                and terminal_info
                and terminal_info.connected
            ):
                return acc_info
            time.sleep(LOGIN_READY_POLL_SECONDS)
        return None

    @staticmethod
    def read_stable_positions_snapshot():
        """读取较稳定的持仓快照。

        账号刚切换时 positions_get() 偶尔返回空或半加载状态。这里固定小次数取样，
        用“订单数更多、总手数更大”的样本作为最可信快照，避免连续像素滚动那类
        频繁读取带来的资源压力。
        """
        best_positions = []
        best_score = (-1, -1.0)
        for attempt in range(POSITION_SAMPLE_COUNT):
            positions = mt5.positions_get()
            current_positions = list(positions or [])
            total_lots = sum(
                float(getattr(position, "volume", 0.0) or 0.0)
                for position in current_positions
            )
            score = (len(current_positions), total_lots)
            if score >= best_score:
                best_score = score
                best_positions = current_positions

            if attempt < POSITION_SAMPLE_COUNT - 1:
                time.sleep(POSITION_SAMPLE_DELAY_SECONDS)

        return best_positions

    def _emit_account(self, login_str, record, callbacks):
        """更新内存缓存并通知 UI。"""
        self.accounts_data[login_str] = record
        callbacks.on_account(dict(record))

    def _finalize_account_record(
        self,
        login_str,
        server,
        exe_path,
        acc_info,
        position_metrics,
        history_totals,
        today_profit_result,
        prev,
    ):
        """合成最终账号记录。

        swap 字段历史上用于展示“库存费/差额”概念。若历史加载成功，使用
        balance - deposit + withdrawal - closed_profit 推导；历史未加载时保留旧值。
        """
        deposit = history_totals["deposit"]
        withdrawal = history_totals["withdrawal"]
        closed_profit = history_totals["closed_profit"]
        if history_totals.get("history_loaded"):
            swap = acc_info.balance - deposit + withdrawal - closed_profit
        else:
            swap = float(prev.get("swap", 0.0) or 0.0)

        return {
            "login": login_str,
            "server": server,
            "exe_path": exe_path,
            "name": acc_info.name,
            "deposit": deposit,
            "withdrawal": withdrawal,
            "balance": acc_info.balance,
            "closed_profit": closed_profit,
            "swap_total": history_totals.get("swap_total", 0.0),
            "commission_total": history_totals.get("commission_total", 0.0),
            "today_closed_profit": today_profit_result["value"],
            "today_closed_profit_loaded": today_profit_result["loaded"],
            "today_history_deals_count": today_profit_result["deals_count"],
            "today_closed_deals_count": today_profit_result["closed_deals_count"],
            "today_history_status": today_profit_result["history_status"],
            "today_history_warmup_days": today_profit_result["warmup_days"],
            "today_history_warmup_deals_count": today_profit_result[
                "warmup_deals_count"
            ],
            "today_history_warmup_orders_count": today_profit_result[
                "warmup_orders_count"
            ],
            "today_history_source": today_profit_result["source"],
            "today_history_warmup_7d_deals_count": today_profit_result[
                "warmup_7d_deals_count"
            ],
            "today_history_warmup_7d_orders_count": today_profit_result[
                "warmup_7d_orders_count"
            ],
            "swap": swap,
            "equity": acc_info.equity,
            "profit": acc_info.profit,
            **position_metrics,
            "history_checkpoint": history_totals["history_checkpoint"],
            "history_stats_mode": history_totals["history_stats_mode"],
            "history_loaded": history_totals.get("history_loaded", False),
            "cash_flow_records": history_totals.get("cash_flow_records", []),
            "update_time": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "status": STATUS_SUCCESS,
        }

    def sync(
        self,
        manual=False,
        target_login: Optional[str] = None,
        callbacks: Optional[SyncCallbacks] = None,
    ):
        """执行一次账号同步。

        manual=True 时忽略授权冷却，适合用户手动强制刷新；target_login 只刷新
        单个卡片。普通自动刷新会按发现到的账号顺序依次处理。
        """
        callbacks = callbacks or SyncCallbacks()
        target_login = str(target_login) if target_login is not None else None
        cache_dirty = False
        processed = 0

        callbacks.on_status("检测MT5")

        discovery_result = self.discovery_service.discover_accounts(
            self.accounts_data,
            target_login=target_login,
        )
        terminal_exes = discovery_result["terminal_exes"]
        discovered_accounts = discovery_result["accounts"]

        if not terminal_exes:
            callbacks.on_status("未检测到MT5")
            result = {"ok": False, "processed": 0, "message": "no_terminals"}
            callbacks.on_finished(result)
            return result

        if target_login is not None:
            discovered_accounts = [
                account
                for account in discovered_accounts
                if str(account["login"]) == target_login
            ]

        if not discovered_accounts:
            callbacks.on_status("未发现账号")
            result = {"ok": False, "processed": 0, "message": "no_accounts"}
            callbacks.on_finished(result)
            return result

        accounts_by_terminal = {}
        for account in discovered_accounts:
            # 同一个 terminal.exe 下可能保存多个账号；必须先 initialize 该终端，
            # 再逐个 login 读取，最后 shutdown。
            accounts_by_terminal.setdefault(account["exe_path"], []).append(account)

        history = HistoryCalculator(mt5, self.accounts_data)
        total_accounts = len(discovered_accounts)
        account_index = 0

        for exe_path, terminal_accounts in accounts_by_terminal.items():
            init_ok = mt5.initialize(path=exe_path, timeout=5000)
            if not init_ok:
                logger.warning(
                    "MT5 initialize failed. exe=%s error=%s",
                    exe_path,
                    mt5.last_error(),
                )
                for account in terminal_accounts:
                    login_str = str(account["login"])
                    record = self.make_preserved_account_record(
                        login_str, STATUS_TERMINAL_NOT_READY
                    )
                    record.update({
                        "server": account.get("server", ""),
                        "exe_path": exe_path,
                    })
                    self._emit_account(login_str, record, callbacks)
                    cache_dirty = True
                continue

            active_acc = mt5.account_info()
            orig_login = active_acc.login if active_acc else None
            orig_server = active_acc.server if active_acc else None

            try:
                for account in terminal_accounts:
                    account_index += 1
                    login = account["login"]
                    server = account["server"]
                    login_str = str(login)

                    if not manual and self.is_auth_cooldown_active(login_str):
                        # 自动刷新时跳过短时间内刚失败过的账号，降低 MT5 弹窗和日志噪声。
                        record = self.make_preserved_account_record(
                            login_str, STATUS_AUTH_COOLDOWN
                        )
                        record.update({"server": server, "exe_path": exe_path})
                        self._emit_account(login_str, record, callbacks)
                        cache_dirty = True
                        continue

                    prev = self.accounts_data.get(login_str, {})
                    syncing_record = self.make_preserved_account_record(
                        login_str, STATUS_SYNCING
                    )
                    syncing_record.update({
                        "server": server,
                        "exe_path": exe_path,
                        "name": prev.get("name", "---"),
                    })
                    self._emit_account(login_str, syncing_record, callbacks)

                    callbacks.on_status(f"读取账号 {account_index}/{total_accounts}")

                    current_acc = mt5.account_info()
                    if (
                        current_acc
                        and current_acc.login == login
                        and current_acc.server == server
                    ):
                        # 当前终端已经在目标账号，无需再次 login，能减少切换延迟。
                        acc_info = current_acc
                        logger.info(
                            "Using already active MT5 account login=%s server=%s",
                            login,
                            server,
                        )
                    else:
                        login_result = mt5.login(
                            login=login, password="", server=server
                        )
                        logger.info(
                            "Requested MT5 account switch login=%s server=%s "
                            "result=%s error=%s",
                            login,
                            server,
                            login_result,
                            mt5.last_error(),
                        )
                        acc_info = self.wait_for_account_ready(login)

                    if not acc_info:
                        logger.warning(
                            "Account not ready after login. login=%s server=%s "
                            "error=%s",
                            login,
                            server,
                            mt5.last_error(),
                        )
                        self.set_auth_failure_cooldown(login_str)
                        record = self.make_preserved_account_record(
                            login_str, STATUS_PASSWORD_INVALID
                        )
                        record.update({"server": server, "exe_path": exe_path})
                        self._emit_account(login_str, record, callbacks)
                        cache_dirty = True
                        continue

                    self.clear_auth_failure_cooldown(login_str)
                    positions = self.read_stable_positions_snapshot()
                    position_metrics = calculate_position_metrics(
                        positions,
                        mt5,
                        acc_info.equity,
                        acc_info.profit,
                        self.contract_size_cache,
                    )

                    realtime_record = self.make_preserved_account_record(
                        login_str, STATUS_SYNCING
                    )
                    realtime_record.update({
                        "server": server,
                        "exe_path": exe_path,
                        "name": acc_info.name,
                        "balance": acc_info.balance,
                        "equity": acc_info.equity,
                        "profit": acc_info.profit,
                        **position_metrics,
                    })
                    self._emit_account(login_str, realtime_record, callbacks)

                    history_probe = history.probe_safe_recent_history()
                    history_totals = history.calculate_history_totals_incremental(
                        login_str, history_probe
                    )
                    if (
                        history_totals.get("history_loaded")
                        and not history.history_totals_cover_probe(
                            history_totals, history_probe
                        )
                    ):
                        # 若增量 checkpoint 没覆盖到刚探测到的近期成交，说明历史窗口可能
                        # 不完整；保留旧历史累计比写入错误小值更安全。
                        history_totals = history.preserved_history_totals(
                            prev, "history_probe_checkpoint_mismatch"
                        )

                    today_profit_result = history.calculate_today_closed_profit(
                        history_probe
                    )
                    final_record = self._finalize_account_record(
                        login_str,
                        server,
                        exe_path,
                        acc_info,
                        position_metrics,
                        history_totals,
                        today_profit_result,
                        prev,
                    )
                    self._emit_account(login_str, final_record, callbacks)
                    cache_dirty = True
                    processed += 1
            finally:
                if orig_login:
                    # 尽量恢复终端原本停留的账号，减少对用户 MT5 客户端的干扰。
                    current_acc = mt5.account_info()
                    if not current_acc or current_acc.login != orig_login:
                        mt5.login(login=orig_login, password="", server=orig_server)
                mt5.shutdown()

        if cache_dirty:
            self.save_cache()

        result = {
            "ok": True,
            "processed": processed,
            "message": "completed",
            "updated_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        callbacks.on_status(f"同步完成 {result['updated_at']}")
        callbacks.on_finished(result)
        return result
