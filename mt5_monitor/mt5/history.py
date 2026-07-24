# -*- coding: utf-8 -*-
"""MT5 历史成交统计。

这个模块负责从 MT5 的 history_orders_get/history_deals_get 中计算：

- 入金/出金总计
- 已平仓利润
- 库存费和手续费总计
- 今日已平仓利润
- 用于增量更新的历史 checkpoint

MT5 历史接口在账号刚切换后有概率短时间返回不完整数据，因此这里有两层保护：
1. 对今日成交做固定小次数取样，并选择“成交更多”的样本。
2. 对历史累计使用 checkpoint 增量计算，发现回退或校验失败时保留旧缓存。
"""
import datetime
import time

from mt5_monitor.config import (
    MT5_HISTORY_TIMEZONE,
    TODAY_HISTORY_SAMPLE_COUNT,
    TODAY_HISTORY_SAMPLE_DELAY_SECONDS,
    TODAY_HISTORY_STABLE_SAMPLE_LIMIT,
    TODAY_HISTORY_WARMUP_DAYS,
)


class HistoryCalculator:
    """围绕 MT5 历史接口的稳定计算器。"""

    def __init__(self, mt5_module, accounts_data):
        self.mt5 = mt5_module
        self.accounts_data = accounts_data

    @staticmethod
    def _deal_sort_key(deal):
        """成交排序键。

        优先使用 time_msc，保证同一秒内的成交也能按真实顺序处理；ticket 作为
        最后兜底，避免多个成交时间完全一致时排序不稳定。
        """
        return (
            int(getattr(deal, "time_msc", 0) or 0),
            int(getattr(deal, "time", 0) or 0),
            int(getattr(deal, "ticket", 0) or 0),
        )

    @staticmethod
    def _money_equal(left, right):
        try:
            return abs(float(left) - float(right)) < 0.01
        except (TypeError, ValueError):
            return False

    @staticmethod
    def _new_history_totals(cash_flow_records=None):
        """创建历史累计容器。"""
        return {
            "deposit": 0.0,
            "withdrawal": 0.0,
            "closed_profit": 0.0,
            "swap_total": 0.0,
            "commission_total": 0.0,
            "cash_flow_records": list(cash_flow_records or []),
        }

    @staticmethod
    def _deal_datetime_text(deal):
        timestamp = int(getattr(deal, "time", 0) or 0)
        if timestamp <= 0:
            return ""
        return datetime.datetime.fromtimestamp(timestamp).strftime(
            "%Y-%m-%d %H:%M:%S"
        )

    def _make_cash_flow_record(self, deal):
        """把余额类 deal 转成导出用的入金/出金明细。"""
        if deal.type != self.mt5.DEAL_TYPE_BALANCE or deal.profit == 0:
            return None

        return {
            "type": "入金" if deal.profit > 0 else "出金",
            "amount": float(deal.profit),
            "operation_time": self._deal_datetime_text(deal),
            "ticket": int(getattr(deal, "ticket", 0) or 0),
            "time_msc": int(getattr(deal, "time_msc", 0) or 0),
        }

    @staticmethod
    def _cash_flow_records_have_amount(records):
        if not isinstance(records, list):
            return False
        return all(
            not isinstance(record, dict) or "amount" in record
            for record in records
        )

    def _apply_history_deal(self, totals, deal):
        """把单条历史 deal 累加到 totals。

        MT5 中入金/出金属于 DEAL_TYPE_BALANCE，真实交易盈亏属于 BUY/SELL
        deal；库存费和手续费则无论 deal 类型都需要累计。
        """
        totals["swap_total"] += float(getattr(deal, "swap", 0.0) or 0.0)
        totals["commission_total"] += (
            float(getattr(deal, "commission", 0.0) or 0.0)
            + float(getattr(deal, "fee", 0.0) or 0.0)
        )

        if deal.type == self.mt5.DEAL_TYPE_BALANCE:
            if deal.profit > 0:
                totals["deposit"] += deal.profit
            else:
                totals["withdrawal"] += abs(deal.profit)

            cash_flow_record = self._make_cash_flow_record(deal)
            if cash_flow_record:
                totals["cash_flow_records"].append(cash_flow_record)
        elif deal.type in (self.mt5.DEAL_TYPE_BUY, self.mt5.DEAL_TYPE_SELL):
            totals["closed_profit"] += deal.profit

    def _make_history_checkpoint(self, deal, totals):
        """记录最新已处理 deal 及当时累计值，用于下次增量计算。"""
        if deal is None:
            return {}

        return {
            "last_deal_ticket": int(getattr(deal, "ticket", 0) or 0),
            "last_deal_order": int(getattr(deal, "order", 0) or 0),
            "last_deal_time": int(getattr(deal, "time", 0) or 0),
            "last_deal_time_msc": int(getattr(deal, "time_msc", 0) or 0),
            "deposit": totals["deposit"],
            "withdrawal": totals["withdrawal"],
            "closed_profit": totals["closed_profit"],
            "swap_total": totals.get("swap_total", 0.0),
            "commission_total": totals.get("commission_total", 0.0),
        }

    def _history_checkpoint_matches_cache(self, checkpoint, prev):
        if not checkpoint:
            return False

        return (
            self._money_equal(checkpoint.get("deposit"), prev.get("deposit", 0.0))
            and self._money_equal(
                checkpoint.get("withdrawal"), prev.get("withdrawal", 0.0)
            )
            and self._money_equal(
                checkpoint.get("closed_profit"), prev.get("closed_profit", 0.0)
            )
        )

    @staticmethod
    def _history_checkpoint_matches_deal(checkpoint, deal):
        if not checkpoint or deal is None:
            return False

        return (
            int(getattr(deal, "ticket", 0) or 0)
            == int(checkpoint.get("last_deal_ticket", 0) or 0)
            and int(getattr(deal, "order", 0) or 0)
            == int(checkpoint.get("last_deal_order", 0) or 0)
            and int(getattr(deal, "time", 0) or 0)
            == int(checkpoint.get("last_deal_time", 0) or 0)
            and int(getattr(deal, "time_msc", 0) or 0)
            == int(checkpoint.get("last_deal_time_msc", 0) or 0)
        )

    @staticmethod
    def _history_checkpoint_key(checkpoint):
        return (
            int(checkpoint.get("last_deal_time_msc", 0) or 0),
            int(checkpoint.get("last_deal_time", 0) or 0),
            int(checkpoint.get("last_deal_ticket", 0) or 0),
        )

    def history_totals_cover_probe(self, history_totals, history_probe):
        if not history_probe or not history_probe.get("loaded"):
            return False

        probe_deals = history_probe.get("deals") or []
        if not probe_deals:
            return False

        checkpoint = history_totals.get("history_checkpoint", {})
        if not checkpoint:
            return False

        latest_probe_deal = max(probe_deals, key=self._deal_sort_key)
        return self._history_checkpoint_key(checkpoint) >= self._deal_sort_key(
            latest_probe_deal
        )

    def validate_history_checkpoint(self, checkpoint, prev):
        """校验缓存中的 checkpoint 是否仍能在 MT5 历史中找到。

        如果客户切换电脑、MT5 历史缓存被清理，或者服务器返回窗口异常，旧
        checkpoint 可能不可靠；不校验就直接增量会导致累计值缺失。
        """
        if not self._history_checkpoint_matches_cache(checkpoint, prev):
            return False

        last_time = int(checkpoint.get("last_deal_time", 0) or 0)
        if last_time <= 0:
            return False

        date_from = self._mt5_history_datetime(max(0, last_time - 2))
        date_to = self._mt5_history_datetime(last_time + 2)
        history_result = self._safe_history_range(date_from, date_to)
        deals = history_result["deals"]
        if deals is None:
            return False

        return any(
            self._history_checkpoint_matches_deal(checkpoint, deal)
            for deal in deals
        )

    @staticmethod
    def preserved_history_totals(prev, mode):
        return {
            "deposit": float(prev.get("deposit", 0.0) or 0.0),
            "withdrawal": float(prev.get("withdrawal", 0.0) or 0.0),
            "closed_profit": float(prev.get("closed_profit", 0.0) or 0.0),
            "swap_total": float(prev.get("swap_total", 0.0) or 0.0),
            "commission_total": float(prev.get("commission_total", 0.0) or 0.0),
            "cash_flow_records": list(prev.get("cash_flow_records", [])),
            "history_checkpoint": dict(prev.get("history_checkpoint", {}) or {}),
            "history_stats_mode": mode,
            "history_loaded": False,
        }

    @staticmethod
    def _history_totals_regressed_from_cache(totals, prev):
        if not prev:
            return False

        def money(value):
            try:
                return float(value or 0.0)
            except (TypeError, ValueError):
                return 0.0

        checkpoint = prev.get("history_checkpoint") or {}
        if not isinstance(checkpoint, dict):
            checkpoint = {}

        for key in ("deposit", "withdrawal"):
            previous_value = max(money(prev.get(key)), money(checkpoint.get(key)))
            current_value = money(totals.get(key))
            if previous_value > 0.0 and current_value + 0.01 < previous_value:
                return True

        return False

    def calculate_history_totals_from_checkpoint(self, prev, mode):
        """从未验证 checkpoint 尝试继续计算。

        这是介于“完全保留旧值”和“全量重算”之间的折中：如果 checkpoint 附近
        仍能取到后续成交，就尽量用增量；取不到再回退全量。
        """
        checkpoint = prev.get("history_checkpoint")
        if not isinstance(checkpoint, dict) or not checkpoint:
            return None

        last_time = int(checkpoint.get("last_deal_time", 0) or 0)
        last_time_msc = int(checkpoint.get("last_deal_time_msc", 0) or 0)
        last_ticket = int(checkpoint.get("last_deal_ticket", 0) or 0)
        if last_time <= 0:
            return None

        date_from = self._mt5_history_datetime(max(0, last_time - 1))
        date_to = self._mt5_history_now() + datetime.timedelta(days=1)
        history_result = self._safe_history_range(date_from, date_to)
        deals = history_result["deals"]
        if deals is None:
            return None

        totals = self._new_history_totals(prev.get("cash_flow_records", []))
        totals["deposit"] = float(checkpoint.get("deposit", 0.0) or 0.0)
        totals["withdrawal"] = float(checkpoint.get("withdrawal", 0.0) or 0.0)
        totals["closed_profit"] = float(
            checkpoint.get("closed_profit", 0.0) or 0.0
        )
        totals["swap_total"] = float(
            checkpoint.get("swap_total", prev.get("swap_total", 0.0)) or 0.0
        )
        totals["commission_total"] = float(
            checkpoint.get(
                "commission_total", prev.get("commission_total", 0.0)
            )
            or 0.0
        )

        last_deal = None
        for deal in sorted(deals, key=self._deal_sort_key):
            deal_time_msc = int(getattr(deal, "time_msc", 0) or 0)
            deal_ticket = int(getattr(deal, "ticket", 0) or 0)
            if (
                deal_time_msc < last_time_msc
                or (
                    deal_time_msc == last_time_msc
                    and deal_ticket <= last_ticket
                )
            ):
                continue

            self._apply_history_deal(totals, deal)
            last_deal = deal

        return {
            **totals,
            "history_checkpoint": (
                self._make_history_checkpoint(last_deal, totals)
                if last_deal is not None
                else dict(checkpoint)
            ),
            "history_stats_mode": (
                mode if last_deal is not None else f"{mode}_no_new_deals"
            ),
            "history_loaded": True,
        }

    def calculate_history_totals_full(self, prev=None):
        """全量扫描历史成交。

        只在首次加载、缓存结构不完整、checkpoint 校验失败等场景使用。全量扫描
        成本更高，但能修复长期累计值。
        """
        prev = prev or {}
        date_from = datetime.datetime(2000, 1, 1, tzinfo=MT5_HISTORY_TIMEZONE)
        date_to = self._mt5_history_now() + datetime.timedelta(days=1)
        history_result = self._safe_history_range(date_from, date_to)
        deals = history_result["deals"]
        if deals is None:
            return self.preserved_history_totals(prev, "full_history_not_loaded")

        totals = self._new_history_totals()
        last_deal = None
        for deal in sorted(deals, key=self._deal_sort_key):
            self._apply_history_deal(totals, deal)
            last_deal = deal

        if self._history_totals_regressed_from_cache(totals, prev):
            return self.preserved_history_totals(
                prev, "full_history_regressed_from_cache"
            )

        return {
            **totals,
            "history_checkpoint": self._make_history_checkpoint(last_deal, totals),
            "history_stats_mode": "full",
            "history_loaded": True,
        }

    def calculate_history_totals_incremental(self, login_str, history_probe=None):
        """优先用 checkpoint 增量更新历史累计。

        目标是减少 MT5 历史接口压力。若发现缓存缺字段、checkpoint 不可信或接口
        数据回退，就逐级回退到 checkpoint 重试或全量重算。
        """
        prev = self.accounts_data.get(login_str, {})
        if not history_probe or not history_probe.get("loaded"):
            return self.preserved_history_totals(prev, "history_probe_not_loaded")

        checkpoint = prev.get("history_checkpoint")
        if not isinstance(checkpoint, dict):
            checkpoint = {}

        cash_flow_records = prev.get("cash_flow_records")
        if (
            not isinstance(cash_flow_records, list)
            or not self._cash_flow_records_have_amount(cash_flow_records)
        ):
            return self.calculate_history_totals_full(prev)

        if not self.validate_history_checkpoint(checkpoint, prev):
            checkpoint_totals = self.calculate_history_totals_from_checkpoint(
                prev, "incremental_checkpoint_unverified"
            )
            if checkpoint_totals is not None:
                return checkpoint_totals
            return self.calculate_history_totals_full(prev)

        last_time = int(checkpoint.get("last_deal_time", 0) or 0)
        last_time_msc = int(checkpoint.get("last_deal_time_msc", 0) or 0)
        last_ticket = int(checkpoint.get("last_deal_ticket", 0) or 0)
        date_from = self._mt5_history_datetime(max(0, last_time - 1))
        date_to = self._mt5_history_now() + datetime.timedelta(days=1)
        history_result = self._safe_history_range(date_from, date_to)
        deals = history_result["deals"]

        if deals is None:
            return self.preserved_history_totals(
                prev, "incremental_history_not_loaded"
            )

        totals = self._new_history_totals(prev.get("cash_flow_records", []))
        totals["deposit"] = float(checkpoint.get("deposit", 0.0) or 0.0)
        totals["withdrawal"] = float(checkpoint.get("withdrawal", 0.0) or 0.0)
        totals["closed_profit"] = float(
            checkpoint.get("closed_profit", 0.0) or 0.0
        )
        totals["swap_total"] = float(
            checkpoint.get("swap_total", prev.get("swap_total", 0.0)) or 0.0
        )
        totals["commission_total"] = float(
            checkpoint.get(
                "commission_total", prev.get("commission_total", 0.0)
            )
            or 0.0
        )
        last_deal = None
        for deal in sorted(deals, key=self._deal_sort_key):
            deal_time_msc = int(getattr(deal, "time_msc", 0) or 0)
            deal_ticket = int(getattr(deal, "ticket", 0) or 0)
            if (
                deal_time_msc < last_time_msc
                or (
                    deal_time_msc == last_time_msc
                    and deal_ticket <= last_ticket
                )
            ):
                continue

            self._apply_history_deal(totals, deal)
            last_deal = deal

        if last_deal is None:
            return {
                **totals,
                "history_checkpoint": dict(checkpoint),
                "history_stats_mode": "incremental_no_new_deals",
                "history_loaded": True,
            }

        return {
            **totals,
            "history_checkpoint": self._make_history_checkpoint(last_deal, totals),
            "history_stats_mode": "incremental",
            "history_loaded": True,
        }

    def _safe_history_deals_get(self, date_from, date_to):
        try:
            return self.mt5.history_deals_get(date_from, date_to)
        except Exception:
            return None

    def _safe_history_orders_get(self, date_from, date_to):
        try:
            return self.mt5.history_orders_get(date_from, date_to)
        except Exception:
            return None

    def _safe_history_range(self, date_from, date_to):
        """同时读取 orders 和 deals。

        先读 orders 再读 deals 是为了让 MT5 终端预热对应历史窗口；这能提升
        history_deals_get 在账号刚切换后的稳定性。
        """
        orders = self._safe_history_orders_get(date_from, date_to)
        deals = self._safe_history_deals_get(date_from, date_to)
        return {
            "deals": deals,
            "orders_count": self._history_result_count(orders),
            "deals_count": self._history_result_count(deals),
        }

    @staticmethod
    def _history_result_count(result):
        return len(result) if result else 0

    @staticmethod
    def _mt5_history_datetime(timestamp):
        return datetime.datetime.fromtimestamp(timestamp, MT5_HISTORY_TIMEZONE)

    @staticmethod
    def _mt5_history_now():
        return datetime.datetime.now(MT5_HISTORY_TIMEZONE)

    @staticmethod
    def _mt5_history_day_bounds():
        now = HistoryCalculator._mt5_history_now()
        day_start = datetime.datetime.combine(
            now.date(), datetime.time.min, tzinfo=MT5_HISTORY_TIMEZONE
        )
        return day_start, day_start + datetime.timedelta(days=1)

    def _warmup_account_history(self, today_start, date_to, warmup_days):
        """向前扩展一段历史窗口，帮助 MT5 加载今日成交。"""
        warmup_from = today_start - datetime.timedelta(days=warmup_days)

        warmup_result = self._safe_history_range(warmup_from, date_to)
        return {
            "warmup_days": warmup_days,
            "warmup_deals": warmup_result["deals"],
            "warmup_deals_count": warmup_result["deals_count"],
            "warmup_orders_count": warmup_result["orders_count"],
        }

    @staticmethod
    def _filter_history_deals_by_window(deals, date_from, date_to):
        """用 epoch 秒过滤时间窗口，避免时区对象差异造成比较异常。"""
        if not deals:
            return []

        start_ts = int(date_from.timestamp())
        end_ts = int(date_to.timestamp())
        return [
            deal
            for deal in deals
            if start_ts <= int(getattr(deal, "time", 0) or 0) < end_ts
        ]

    def _make_today_closed_profit_result(
        self,
        deals,
        closed_entries,
        today_start,
        date_to,
        source,
        warmup_days=0,
        warmup_deals_count=0,
        warmup_orders_count=0,
        warmup_7d_deals_count=0,
        warmup_7d_orders_count=0,
    ):
        """生成今日平仓利润结果。

        只统计平仓 entry：OUT、INOUT、OUT_BY。开仓 deal 不计入今日平仓利润。
        """
        today_deals = self._filter_history_deals_by_window(
            deals, today_start, date_to
        )
        closed_deals = [
            deal
            for deal in today_deals
            if (
                deal.type in (self.mt5.DEAL_TYPE_BUY, self.mt5.DEAL_TYPE_SELL)
                and int(getattr(deal, "entry", -1)) in closed_entries
            )
        ]

        return {
            "loaded": True,
            "value": sum(
                float(getattr(deal, "profit", 0.0) or 0.0)
                for deal in closed_deals
            ),
            "deals_count": len(today_deals),
            "closed_deals_count": len(closed_deals),
            "history_status": source,
            "source": source,
            "warmup_days": warmup_days,
            "warmup_deals_count": warmup_deals_count,
            "warmup_orders_count": warmup_orders_count,
            "warmup_7d_deals_count": warmup_7d_deals_count,
            "warmup_7d_orders_count": warmup_7d_orders_count,
        }

    def probe_safe_recent_history(self):
        """用固定小次数取样，寻找最可信的近期历史窗口。

        MT5 在切换账号后，今天的历史数据可能需要一点时间才完整。这里不会无限
        轮询，而是做少量 7 天 warmup 取样，选择今日成交数/总成交数最高的样本。
        """
        today_start, date_to = self._mt5_history_day_bounds()
        warmup_deals_count = 0
        warmup_orders_count = 0
        warmup_days = 0
        warmup_7d_deals_count = 0
        warmup_7d_orders_count = 0
        best_probe = None

        def make_probe(deals, source, loaded):
            today_deals = self._filter_history_deals_by_window(
                deals, today_start, date_to
            )
            return {
                "loaded": loaded,
                "deals": deals,
                "deals_count": self._history_result_count(deals),
                "today_start": today_start,
                "date_to": date_to,
                "source": source,
                "history_status": source,
                "today_deals_count": len(today_deals),
                "warmup_days": warmup_days,
                "warmup_deals_count": warmup_deals_count,
                "warmup_orders_count": warmup_orders_count,
                "warmup_7d_deals_count": warmup_7d_deals_count,
                "warmup_7d_orders_count": warmup_7d_orders_count,
            }

        def probe_score(probe):
            if not probe or not probe.get("loaded"):
                return (-1, -1)
            return (
                int(probe.get("today_deals_count", 0) or 0),
                int(probe.get("deals_count", 0) or 0),
            )

        def keep_best(probe):
            nonlocal best_probe
            if self._history_result_count(probe.get("deals")) <= 0:
                return False
            if best_probe is None or probe_score(probe) > probe_score(best_probe):
                best_probe = probe
                return True
            return False

        today_result = self._safe_history_range(today_start, date_to)
        if today_result["deals"]:
            keep_best(make_probe(today_result["deals"], "loaded", True))

        stable_samples = 0
        for attempt in range(TODAY_HISTORY_SAMPLE_COUNT):
            warmup_result = self._warmup_account_history(
                today_start, date_to, TODAY_HISTORY_WARMUP_DAYS
            )
            warmup_days = max(warmup_days, warmup_result["warmup_days"])
            warmup_deals_count = max(
                warmup_deals_count, warmup_result["warmup_deals_count"]
            )
            warmup_orders_count = max(
                warmup_orders_count, warmup_result["warmup_orders_count"]
            )
            warmup_7d_deals_count = warmup_result["warmup_deals_count"]
            warmup_7d_orders_count = warmup_result["warmup_orders_count"]

            if warmup_result["warmup_deals"]:
                probe = make_probe(
                    warmup_result["warmup_deals"],
                    "loaded_from_7d_warmup",
                    True,
                )
                if keep_best(probe):
                    stable_samples = 0
                else:
                    stable_samples += 1
            else:
                stable_samples += 1

            if stable_samples >= TODAY_HISTORY_STABLE_SAMPLE_LIMIT:
                break

            if attempt < TODAY_HISTORY_SAMPLE_COUNT - 1:
                time.sleep(TODAY_HISTORY_SAMPLE_DELAY_SECONDS)

        if best_probe is not None:
            return best_probe

        return make_probe(None, "not_loaded_after_sampling", False)

    def calculate_today_closed_profit(self, history_probe=None):
        """计算今日已平仓利润。

        调用方可以传入 probe_safe_recent_history() 的结果，避免同一个账号刷新中
        重复读取 MT5 历史接口。
        """
        if history_probe is None:
            history_probe = self.probe_safe_recent_history()

        if not history_probe["loaded"]:
            return {
                "loaded": False,
                "value": 0.0,
                "deals_count": 0,
                "closed_deals_count": 0,
                "history_status": history_probe["history_status"],
                "source": history_probe["source"],
                "warmup_days": history_probe["warmup_days"],
                "warmup_deals_count": history_probe["warmup_deals_count"],
                "warmup_orders_count": history_probe["warmup_orders_count"],
                "warmup_7d_deals_count": history_probe["warmup_7d_deals_count"],
                "warmup_7d_orders_count": history_probe["warmup_7d_orders_count"],
            }

        closed_entries = {
            self.mt5.DEAL_ENTRY_OUT,
            self.mt5.DEAL_ENTRY_INOUT,
            self.mt5.DEAL_ENTRY_OUT_BY,
        }
        return self._make_today_closed_profit_result(
            history_probe["deals"],
            closed_entries,
            history_probe["today_start"],
            history_probe["date_to"],
            history_probe["source"],
            warmup_days=history_probe["warmup_days"],
            warmup_deals_count=history_probe["warmup_deals_count"],
            warmup_orders_count=history_probe["warmup_orders_count"],
            warmup_7d_deals_count=history_probe["warmup_7d_deals_count"],
            warmup_7d_orders_count=history_probe["warmup_7d_orders_count"],
        )
