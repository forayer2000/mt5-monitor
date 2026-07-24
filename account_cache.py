# -*- coding: utf-8 -*-
"""账号缓存和发现结果合并工具。

MT5 账号来源有两类：终端目录中实际发现的账号，以及 data_cache.json 中上次
成功读取过的账号。本模块负责把两类数据合并成“本轮应该尝试读取的账号列表”，
并提供原子写入 JSON 的工具，避免异常退出时写坏缓存。
"""
import json
import os
import tempfile


DEFAULT_SERVER_BY_LOGIN_PREFIX = {
    "53": "GTCGlobalSA-Server 3",
    "54": "GTCGlobalSA-Server 4",
}


def login_sort_key(login):
    """账号排序键：数字账号按数值排序，非数字账号排在后面。"""
    try:
        return (0, int(login))
    except (TypeError, ValueError):
        return (1, str(login))


def clean_cache_data(cache_data, valid_logins=None):
    """规范化账号缓存结构，并可选地只保留指定账号。"""
    if not isinstance(cache_data, dict):
        return {}

    valid_login_set = None
    if valid_logins is not None:
        valid_login_set = {str(login) for login in valid_logins}

    cleaned = {}
    for cache_key, account in cache_data.items():
        if not isinstance(account, dict):
            continue

        login = str(cache_key)
        stored_login = str(account.get("login", login))
        if stored_login != login:
            continue

        if valid_login_set is not None and login not in valid_login_set:
            continue

        normalized = dict(account)
        normalized["login"] = login
        cleaned[login] = normalized

    return cleaned


def infer_server_for_login(login, server_by_prefix=None):
    """根据账号前缀推断服务器，作为缓存缺失 server 时的兜底。"""
    mapping = server_by_prefix or DEFAULT_SERVER_BY_LOGIN_PREFIX
    login_text = str(login)
    for prefix, server in mapping.items():
        if login_text.startswith(prefix):
            return server
    return None


def infer_exe_for_cached_account(server, terminal_exes, discovered_accounts):
    """为缓存账号推断可用 terminal.exe。"""
    for account in discovered_accounts:
        if account.get("server") == server and account.get("exe_path"):
            return account["exe_path"]

    if terminal_exes:
        return terminal_exes[0]
    return None


def build_cached_account_candidates(
    accounts_data,
    discovered_accounts,
    terminal_exes,
    target_login=None,
    server_by_prefix=None,
):
    """把缓存中存在但本次未发现的账号补入待读取列表。

    客户端有时只能发现当前登录账号；用缓存补齐可避免“第二个账号登录后第一个
    账号从列表消失”的问题。
    """
    existing_keys = {
        (str(account.get("login")), account.get("server"))
        for account in discovered_accounts
    }
    candidates = []
    target_login = str(target_login) if target_login is not None else None

    for login, cached_account in sorted(
        accounts_data.items(), key=lambda item: login_sort_key(item[0])
    ):
        login_str = str(login)
        if target_login is not None and login_str != target_login:
            continue

        server = cached_account.get("server") or infer_server_for_login(
            login_str, server_by_prefix=server_by_prefix
        )
        if not server:
            candidates.append({
                "login": login_str,
                "error": "server_not_available",
            })
            continue

        key = (login_str, server)
        if key in existing_keys:
            continue

        exe_path = cached_account.get("exe_path")
        if exe_path not in terminal_exes:
            exe_path = infer_exe_for_cached_account(
                server, terminal_exes, discovered_accounts
            )

        if not exe_path:
            candidates.append({
                "login": login_str,
                "server": server,
                "error": "terminal_exe_not_available",
            })
            continue

        try:
            login_value = int(login_str)
        except ValueError:
            candidates.append({
                "login": login_str,
                "server": server,
                "error": "login_not_numeric",
            })
            continue

        candidate = {
            "login": login_value,
            "server": server,
            "exe_path": exe_path,
            "source": (
                "local_cache"
                if cached_account.get("server") else
                "local_cache_inferred_server"
            ),
        }
        discovered_accounts.append(candidate)
        existing_keys.add(key)
        candidates.append(candidate)

    return candidates


def load_cache_file(path, logger=None):
    """读取账号缓存文件。"""
    if not os.path.exists(path):
        return {}

    try:
        with open(path, "r", encoding="utf-8") as file:
            return clean_cache_data(json.load(file))
    except Exception as exc:
        if logger:
            logger.exception("Error loading cache: %s", exc)
        return {}


def atomic_save_json(path, data, logger=None):
    """原子写 JSON：先写临时文件，再替换目标文件。"""
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    fd, temp_path = tempfile.mkstemp(
        prefix=f".{os.path.basename(path)}.",
        suffix=".tmp",
        dir=directory,
        text=True,
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(data, file, indent=4, ensure_ascii=False)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temp_path, path)
    except Exception as exc:
        try:
            os.remove(temp_path)
        except OSError:
            pass
        if logger:
            logger.exception("Error saving json file %s: %s", path, exc)
        raise
