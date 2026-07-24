# -*- coding: utf-8 -*-
"""监控数据导出入口。

这里负责把账号记录整理成业务 sheet；底层 XLSX 文件结构由根目录
xlsx_exporter.py 写入。拆成两层的原因是：

- 本文件关心“导出哪些字段、sheet 怎么组织”。
- xlsx_exporter.py 只关心“如何生成一个合法 XLSX 包”。
"""
from account_cache import login_sort_key
from xlsx_exporter import write_xlsx_workbook


def _number(value):
    """导出金额统一保留 2 位小数。"""
    try:
        return f"{float(value or 0.0):.2f}"
    except (TypeError, ValueError):
        return "0.00"


def build_summary_rows(records):
    """构建账号汇总 sheet 的行数据。"""
    rows = []
    for account in sorted(records, key=lambda item: login_sort_key(item.get("login"))):
        rows.append({
            "账号": str(account.get("login", "")),
            "名字": account.get("name", ""),
            "入金总计": _number(account.get("deposit")),
            "出金总计": _number(account.get("withdrawal")),
            "当前净值": _number(account.get("equity")),
            "已平仓利润": _number(account.get("closed_profit")),
            "库存费总计": _number(account.get("swap_total", account.get("swap"))),
            "手续费总计": _number(account.get("commission_total")),
            "更新时间": account.get("update_time", ""),
        })
    return rows


def build_cash_flow_rows(records):
    """构建出入金流水 sheet 的行数据。"""
    rows = []
    for account in sorted(records, key=lambda item: login_sort_key(item.get("login"))):
        login = str(account.get("login", ""))
        name = account.get("name", "")
        for record in account.get("cash_flow_records", []) or []:
            if not isinstance(record, dict):
                continue
            rows.append({
                "账号id": login,
                "姓名": name,
                "类型": record.get("type", ""),
                "操作时间": record.get("operation_time", ""),
                "金额": _number(record.get("amount")),
            })
    rows.sort(key=lambda row: (row["账号id"], row["操作时间"], row["类型"]))
    return rows


def export_monitor_xlsx(filepath, records):
    """导出两个 sheet：账号汇总、出入金流水。"""
    summary_headers = [
        "账号",
        "名字",
        "入金总计",
        "出金总计",
        "当前净值",
        "已平仓利润",
        "库存费总计",
        "手续费总计",
        "更新时间",
    ]
    cash_flow_headers = ["账号id", "姓名", "类型", "操作时间", "金额"]
    summary_rows = build_summary_rows(records)
    cash_flow_rows = build_cash_flow_rows(records)

    sheets = [
        {
            "name": "账户汇总",
            "headers": summary_headers,
            "rows": [
                [row.get(header, "") for header in summary_headers]
                for row in summary_rows
            ],
            "widths": [14, 16, 16, 16, 16, 16, 16, 16, 22],
        },
        {
            "name": "出入金流水",
            "headers": cash_flow_headers,
            "rows": [
                [row.get(header, "") for header in cash_flow_headers]
                for row in cash_flow_rows
            ],
            "widths": [16, 16, 12, 22, 16],
        },
    ]
    write_xlsx_workbook(filepath, sheets)
    return len(summary_rows), len(cash_flow_rows)
