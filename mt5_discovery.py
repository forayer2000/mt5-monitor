# -*- coding: utf-8 -*-
"""MT5 终端和账号发现。

发现账号比读取账号更复杂：MT5 只暴露当前连接的账号，但终端数据目录里会保存
bases/<server>/trades/<login> 这样的缓存结构。本模块会同时扫描：

- 正在运行的 terminal64.exe / terminal.exe。
- 对应 MetaQuotes Terminal 数据目录。
- bases/trades 里的已保存账号。
- 当前活动会话账号。
- data_cache.json 里的历史账号候选。
"""
import os

import psutil
import MetaTrader5 as mt5

from account_cache import (
    DEFAULT_SERVER_BY_LOGIN_PREFIX,
    build_cached_account_candidates,
)
from app_logging import logger as default_logger


class AccountDiscoveryService:
    """负责把本机可用 MT5 账号整理成待读取列表。"""

    def __init__(
        self,
        logger=None,
        server_by_prefix=None,
        mt5_module=None,
    ):
        self.logger = logger or default_logger
        self.server_by_prefix = (
            server_by_prefix or DEFAULT_SERVER_BY_LOGIN_PREFIX
        )
        self.mt5 = mt5_module or mt5
        self.terminal_data_path_cache = {}

    def get_running_terminals(self):
        """扫描正在运行的 MT5 终端进程。"""
        terminals = []
        for proc in psutil.process_iter(["name", "exe"]):
            try:
                name = (proc.info["name"] or "").lower()
                if name in ("terminal64.exe", "terminal.exe"):
                    exe = proc.info["exe"]
                    if exe and exe not in terminals:
                        terminals.append(exe)
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                pass
        return terminals

    def scan_active_terminal_account(self, exe_path):
        """通过 MT5 API 读取当前终端已登录账号。

        当 bases/trades 目录缺失或只保存了部分账号时，这个兜底可以至少发现
        当前已经登录的账号。
        """
        try:
            init_ok = self.mt5.initialize(path=exe_path, timeout=5000)
            if not init_ok:
                self.logger.warning(
                    "Active account fallback initialize failed. exe=%s error=%s",
                    exe_path, self.mt5.last_error()
                )
                return None

            acc_info = self.mt5.account_info()
            if not acc_info:
                self.logger.warning(
                    "Active account fallback found no account. exe=%s error=%s",
                    exe_path, self.mt5.last_error()
                )
                return None

            self.logger.info(
                "Active account fallback found login=%s server=%s exe=%s",
                acc_info.login, acc_info.server, exe_path
            )
            return {
                "login": int(acc_info.login),
                "server": acc_info.server,
                "active_only": True,
                "source": "active_session",
            }
        except Exception as exc:
            self.logger.exception(
                "Active account fallback failed. exe=%s error=%s",
                exe_path, exc
            )
            return None
        finally:
            try:
                self.mt5.shutdown()
            except Exception:
                pass

    def get_terminal_data_path(self, exe_path):
        """根据 terminal.exe 路径反查 MetaQuotes 数据目录。

        MT5 在 %APPDATA%\\MetaQuotes\\Terminal\\<hash> 下保存数据，origin.txt
        记录该数据目录对应的终端安装路径。
        """
        cache_key = os.path.normcase(os.path.normpath(exe_path))
        cached_path = self.terminal_data_path_cache.get(cache_key)
        if cached_path and os.path.exists(cached_path):
            return cached_path

        appdata_terminal_dir = os.path.expandvars(r"%APPDATA%\MetaQuotes\Terminal")
        if not os.path.exists(appdata_terminal_dir):
            self.logger.warning(
                "MetaQuotes Terminal appdata directory not found: %s",
                appdata_terminal_dir
            )
            return None

        exe_dir = os.path.normpath(os.path.dirname(exe_path)).lower()

        for folder in os.listdir(appdata_terminal_dir):
            folder_path = os.path.join(appdata_terminal_dir, folder)
            if not os.path.isdir(folder_path):
                continue

            origin_txt_path = os.path.join(folder_path, "origin.txt")
            if not os.path.exists(origin_txt_path):
                continue

            for encoding in ("utf-16le", "utf-8"):
                try:
                    with open(origin_txt_path, "rb") as file:
                        raw_bytes = file.read()
                    text = raw_bytes.decode(encoding)
                    clean_text = text.replace("\ufeff", "").replace("\x00", "").strip()
                    normalized_text = os.path.normpath(clean_text).lower()
                    if normalized_text == exe_dir:
                        self.terminal_data_path_cache[cache_key] = folder_path
                        return folder_path
                except Exception:
                    pass

        self.logger.warning("No data path matched for terminal exe: %s", exe_path)
        return None

    def scan_saved_accounts(self, data_path):
        """扫描 bases/<server>/trades/<login> 目录中的已保存账号。"""
        accounts = []
        bases_path = os.path.join(data_path, "bases")
        if not os.path.exists(bases_path):
            self.logger.warning("bases path not found: %s", bases_path)
            return accounts

        for server_folder in os.listdir(bases_path):
            server_path = os.path.join(bases_path, server_folder)
            if not os.path.isdir(server_path) or server_folder == "Default":
                continue

            trades_path = os.path.join(server_path, "trades")
            if not os.path.isdir(trades_path):
                continue

            for login_folder in os.listdir(trades_path):
                if login_folder.isdigit():
                    accounts.append({
                        "login": int(login_folder),
                        "server": server_folder,
                        "source": "bases_cache",
                    })
        return accounts

    def discover_accounts(self, accounts_data, target_login=None):
        """发现本轮要读取的账号。

        返回值同时包含成功发现的账号、扫描细节、从缓存补入的账号以及跳过原因，
        方便后续日志排查客户环境问题。
        """
        terminal_exes = self.get_running_terminals()
        self.logger.info(
            "Detected MT5 terminal count=%s paths=%s",
            len(terminal_exes), terminal_exes
        )

        discovered_accounts = []
        terminal_scan_details = []
        for exe_path in terminal_exes:
            data_path = self.get_terminal_data_path(exe_path)
            accounts = self.scan_saved_accounts(data_path) if data_path else []
            active_account = self.scan_active_terminal_account(exe_path)
            if active_account and not any(
                str(account.get("login")) == str(active_account["login"])
                and account.get("server") == active_account.get("server")
                for account in accounts
            ):
                accounts.insert(0, active_account)

            for account in accounts:
                account["exe_path"] = exe_path
                discovered_accounts.append(account)

            detail = {
                "exe_path": exe_path,
                "data_path": data_path,
                "accounts": [
                    {
                        "login": account.get("login"),
                        "server": account.get("server"),
                        "source": account.get("source", "unknown"),
                    }
                    for account in accounts
                ],
            }
            terminal_scan_details.append(detail)
            self.logger.info(
                "Terminal scan result. exe=%s data_path=%s accounts=%s",
                exe_path, data_path, detail["accounts"]
            )

        cached_candidates = build_cached_account_candidates(
            accounts_data,
            discovered_accounts,
            terminal_exes,
            target_login=target_login,
            server_by_prefix=self.server_by_prefix,
        )
        added = [
            {
                "login": candidate.get("login"),
                "server": candidate.get("server"),
                "exe_path": candidate.get("exe_path"),
                "source": candidate.get("source"),
            }
            for candidate in cached_candidates
            if "error" not in candidate
        ]
        skipped = [
            candidate for candidate in cached_candidates
            if "error" in candidate
        ]
        if added:
            self.logger.info("Added cached account candidates: %s", added)
        for candidate in skipped:
            self.logger.warning("Skipped cached account candidate: %s", candidate)

        return {
            "terminal_exes": terminal_exes,
            "accounts": discovered_accounts,
            "terminal_scan_details": terminal_scan_details,
            "cached_candidates_added": added,
            "cached_candidates_skipped": skipped,
        }
