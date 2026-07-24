# -*- coding: utf-8 -*-
"""宏观日历业务服务。

free_sources.py 只负责抓取和解析原始网页；本模块负责把原始行转成首页可
展示的“黄金相关事件”。这里同时处理：

- 按最近刷新时间做 1 小时间隔判断。
- 未来事件筛选、事件合并和数量限制。
- 已发生事件从旧缓存迁移到 recent。
- 接口失败时回退旧缓存，避免首页日历突然变空。
"""
import datetime

from app_logging import logger
from mt5_monitor.config import (
    MACRO_EVENT_LOOKAHEAD_DAYS,
    MACRO_EVENT_RECENT_LIMIT,
    MACRO_EVENT_UPCOMING_LIMIT,
    MACRO_REFRESH_INTERVAL_MINUTES,
)
from mt5_monitor.macro.free_sources import FreeMacroCalendarClient
from mt5_monitor.macro.gold_events import get_event_definition, match_event_definition
from mt5_monitor.storage.macro_cache import load_macro_cache, save_macro_cache

LOCAL_TZ = datetime.datetime.now().astimezone().tzinfo


def _now():
    """返回带本机时区的当前时间，所有 UI 展示都以本机时区为准。"""
    return datetime.datetime.now(LOCAL_TZ)


def _from_epoch(epoch):
    """把缓存和数据源使用的 epoch 秒转换成本机时区 datetime。"""
    try:
        number = int(epoch)
    except (TypeError, ValueError):
        return None
    return datetime.datetime.fromtimestamp(number, datetime.timezone.utc).astimezone(
        LOCAL_TZ
    )


def _format_datetime(value):
    """首页卡片使用的短时间格式。"""
    if not value:
        return "--"
    return value.strftime("%m-%d %H:%M")


def _format_full_datetime(value):
    """状态栏和缓存使用的完整时间格式。"""
    if not value:
        return "--"
    return value.strftime("%Y-%m-%d %H:%M")


def _parse_full_datetime(value):
    """解析缓存中的完整时间。

    旧版本缓存里只有字符串时间，没有时区信息；这里按本机时区解释，和 UI 展示
    保持一致。解析失败返回 None，让调度逻辑按“无有效缓存”处理。
    """
    text = str(value or "").strip()
    if not text or text == "--":
        return None
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S"):
        try:
            parsed = datetime.datetime.strptime(text, fmt)
            return parsed.replace(tzinfo=LOCAL_TZ)
        except ValueError:
            continue
    return None


def _time_distance(target, now):
    """计算“还有多久/多久前”的文案。

    这里不追求秒级精度，因为宏观事件只需要分钟级提示；低于 1 分钟时仍显示
    1 分钟，避免出现 0 分钟这种不自然的状态。
    """
    if not target:
        return "--"
    delta_seconds = int((target - now).total_seconds())
    future = delta_seconds >= 0
    seconds = abs(delta_seconds)
    days, remainder = divmod(seconds, 86400)
    hours, _ = divmod(remainder, 3600)
    if days > 0:
        text = f"{days}天{hours}小时"
    elif hours > 0:
        text = f"{hours}小时"
    else:
        minutes = max(1, seconds // 60)
        text = f"{minutes}分钟"
    return f"{text}后" if future else f"{text}前"


def next_refresh_time(cache=None, now=None):
    """计算下一次宏观日历自动刷新时间。

    自动刷新以缓存里的 last_refresh_time 为锚点，每 1 小时刷新一次。没有缓存时
    返回 now + 1 小时，真正“是否立即刷新”由 is_refresh_due 负责判断。
    """
    now = now or _now()
    last_refresh = _parse_full_datetime((cache or {}).get("last_refresh_time"))
    interval = datetime.timedelta(minutes=MACRO_REFRESH_INTERVAL_MINUTES)
    if last_refresh:
        candidate = last_refresh + interval
        if candidate > now:
            return candidate
    return now + interval


def seconds_until_next_refresh(cache=None, now=None):
    """返回下一次自动刷新前的秒数，最短保持 60 秒以避免频繁定时。"""
    now = now or _now()
    return max(60, int((next_refresh_time(cache, now) - now).total_seconds()))


def is_refresh_due(cache, now=None):
    """判断宏观日历是否到了 1 小时自动刷新时间。

    没有 last_refresh_time 时直接刷新；有缓存时只要距离上次刷新超过配置间隔，
    就允许后台自动刷新。
    """
    now = now or _now()
    last_refresh = _parse_full_datetime((cache or {}).get("last_refresh_time"))
    if not last_refresh:
        return True
    interval = datetime.timedelta(minutes=MACRO_REFRESH_INTERVAL_MINUTES)
    return now >= last_refresh + interval


class MacroCalendarService:
    """宏观日历服务入口。

    UI 只调用这个类，不直接接触外部网页解析器。这样可以保证：
    - 抓取失败时统一回退缓存。
    - 事件合并、评级、已发生迁移逻辑只有一处。
    - 后续更换数据源时不影响 UI。
    """

    def __init__(self, client=None):
        self.client = client or FreeMacroCalendarClient()

    def load_cache(self):
        """读取缓存，并补充动态计算的下一次刷新时间。"""
        cache = load_macro_cache()
        cache["next_refresh_time"] = _format_full_datetime(next_refresh_time(cache))
        return cache

    def cleanup_cache(self):
        """触发缓存清理。

        实际清理规则在 storage/macro_cache.py；这里保留 service 层入口，方便
        UI 定时调用而不需要了解缓存文件细节。
        """
        cache = load_macro_cache()
        save_macro_cache(cache)
        cache["next_refresh_time"] = _format_full_datetime(next_refresh_time(cache))
        return cache

    def refresh(self):
        """执行一次完整刷新。

        关键设计：recent 不从新接口返回的数据里找，而是从 old_cache 中迁移。
        这样“已发生”展示的是用户之前已经看见过的事件，避免接口临时缺失导致
        刚发生的事件直接消失。
        """
        now = _now()
        old_cache = load_macro_cache()
        try:
            logger.info("Macro calendar refresh start")
            upcoming = self._fetch_upcoming(now)
            recent = self._recent_from_cache(old_cache, now)
            payload = {
                "ok": True,
                "cached": False,
                "last_refresh_time": _format_full_datetime(now),
                "next_refresh_time": _format_full_datetime(next_refresh_time(None, now)),
                "message": "",
                "upcoming": upcoming,
                "recent": recent,
            }
            save_macro_cache(payload)
            logger.info(
                "Macro calendar refresh ok: upcoming=%s recent=%s",
                len(upcoming),
                len(recent),
            )
            return payload
        except Exception as exc:
            logger.exception("Macro calendar refresh failed: %s", exc)
            cache = load_macro_cache()
            cache["ok"] = False
            cache["cached"] = True
            cache["next_refresh_time"] = _format_full_datetime(
                next_refresh_time(cache, now)
            )
            cache["message"] = ""
            return cache

    def _fetch_upcoming(self, now):
        """抓取并筛选未来黄金相关事件。"""
        payload = self.client.get_calendar("usd")
        rows = payload.get("data", []) if isinstance(payload, dict) else []
        logger.info("Macro calendar raw rows: %s", len(rows))
        end = now + datetime.timedelta(days=MACRO_EVENT_LOOKAHEAD_DAYS)
        events = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            indicator = str(row.get("release") or "").lower()
            definition = get_event_definition(indicator)
            if not definition:
                # 优先匹配英文 release/data-event；中文标题来自页面翻译，稳定性略差。
                definition = match_event_definition(
                    row.get("release") or "",
                    row.get("country") or "",
                )
            if not definition:
                # release 匹配失败时再兜底匹配中文标题。
                definition = match_event_definition(
                    row.get("title") or "",
                    row.get("country") or "",
                )
            if not definition:
                continue
            event_time = _from_epoch(row.get("announcement_datetime"))
            if not event_time or event_time < now or event_time > end:
                continue
            events.append(self._event_from_calendar_row(row, definition, event_time, now))

        events = self._merge_related_events(events)
        events.sort(key=lambda item: (item["timestamp"], -int(item["impact"])))
        logger.info("Macro calendar matched upcoming rows: %s", len(events))
        return events[:MACRO_EVENT_UPCOMING_LIMIT]

    @staticmethod
    def _merge_related_events(events):
        """合并同一发布时间、同一主题的多个分项。

        例如 CPI 会同时出现年率、月率、核心年率、核心月率；首页显示成一张
        “美国 CPI / 核心 CPI”卡片更易读。央行讲话单独按“同一天同一类”合并，
        防止一个交易日多个讲话把硬数据挤出列表。
        """
        merged = {}
        daily_groups = {"fed_speech", "ecb_speech", "boe_speech"}
        for event in events:
            group = event.get("group") or event.get("indicator")
            timestamp = int(event.get("timestamp", 0) or 0)
            if group in daily_groups:
                day_key = datetime.datetime.fromtimestamp(
                    timestamp,
                    datetime.timezone.utc,
                ).date()
                key = (day_key, group)
            else:
                key = (timestamp, group)
            current = merged.get(key)
            if not current:
                current = dict(event)
                # indicators 保留被合并的原始事件类型，方便后续调试“为什么合并成这一条”。
                current["indicators"] = [event.get("indicator")]
                current["indicator_count"] = 1
                merged[key] = current
                continue

            current["indicators"].append(event.get("indicator"))
            current["indicator_count"] = len(
                [indicator for indicator in current["indicators"] if indicator]
            )
            current_impact = int(current.get("impact", 0))
            event_impact = int(event.get("impact", 0))
            if (
                event_impact > current_impact
                or int(event.get("group_rank", 100)) < int(current.get("group_rank", 100))
            ):
                # 保留更高影响力或组内优先级更高的分类/原因/来源文案。
                current["category"] = event.get("category", current.get("category", ""))
                current["reason"] = event.get("reason", current.get("reason", ""))
                current["source"] = event.get("source", current.get("source", ""))
                current["group_rank"] = event.get("group_rank", current.get("group_rank", 100))

            current["impact"] = max(current_impact, event_impact)
            current["impact_label"] = MacroCalendarService._impact_label(
                int(current["impact"])
            )

        return list(merged.values())

    @staticmethod
    def _impact_label(impact):
        """把内部数字影响力转换成 UI 标签。"""
        if impact >= 95:
            return "极高"
        if impact >= 85:
            return "高"
        return "关注"

    def _recent_from_cache(self, cache, now):
        """从旧缓存中迁移已经发生的事件。

        注意：这里不会从新抓取的数据直接生成 recent。只有“曾经进入缓存”的
        upcoming/recent，且 timestamp <= now，才会进入已发生列表。
        """
        events = []
        for source in ("recent", "upcoming"):
            for item in cache.get(source, []) or []:
                if not isinstance(item, dict):
                    continue
                try:
                    timestamp = int(item.get("timestamp", 0) or 0)
                except (TypeError, ValueError):
                    continue
                if timestamp > int(now.timestamp()):
                    # 事件仍在未来，不能进入已发生。
                    continue
                event_time = datetime.datetime.fromtimestamp(
                    timestamp,
                    datetime.timezone.utc,
                ).astimezone(LOCAL_TZ)
                event = dict(item)
                event["status"] = "已发生"
                event["impact_label"] = "已发生"
                event["time"] = _format_datetime(event_time)
                event["full_time"] = _format_full_datetime(event_time)
                event["distance"] = _time_distance(event_time, now)
                events.append(event)

        deduped = {}
        for event in events:
            # 同一个事件可能同时存在于旧 recent 和旧 upcoming，用 indicator+timestamp 去重。
            key = (event.get("indicator"), event.get("timestamp"))
            deduped[key] = event
        result = list(deduped.values())
        result.sort(key=lambda item: item["timestamp"], reverse=True)
        return result[:MACRO_EVENT_RECENT_LIMIT]

    def _event_from_calendar_row(self, row, definition, event_time, now):
        """把源数据行和黄金事件定义合并成 UI 可直接使用的事件字典。"""
        source = str(row.get("source") or "")
        if row.get("impact_source"):
            source = f"{source} {row.get('impact_source')}".strip()
        return {
            "indicator": definition.indicator,
            "title": definition.group_title_cn,
            "impact": definition.impact,
            "impact_label": definition.impact_label,
            "category": definition.category_cn,
            "reason": definition.reason_cn,
            "group": definition.group,
            "group_rank": definition.group_rank,
            "time": _format_datetime(event_time),
            "full_time": _format_full_datetime(event_time),
            "distance": _time_distance(event_time, now),
            "timestamp": int(event_time.timestamp()),
            "source": source,
            "status": "待公布",
        }
