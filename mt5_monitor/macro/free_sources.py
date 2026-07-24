# -*- coding: utf-8 -*-
"""免费宏观日历数据源。

本模块只负责“把不同网站的原始日历页面转成统一的行结构”，不负责判断
事件是否与黄金高度相关，也不负责决定最终显示哪些事件。这种分层很重要：

1. 源解析层保持轻量，便于替换网站或修复页面结构变化。
2. 事件筛选和评级统一放在 gold_events.py，避免每个源各自写一套规则。
3. service.py 只消费统一字段，缓存和 UI 不需要知道具体来源。

当前默认源：
- TradingEconomics 中文站：主源，覆盖中、美、欧、英、日，事件跨度较完整。
- 东方财富财经日历：补充源，国内访问稳定，但前瞻窗口和事件覆盖较短。

已经移除 FX678：公开页目前拿不到可解析数据，保留会增加网络请求和排查噪声。
"""
import datetime
import html
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from html.parser import HTMLParser

from app_logging import logger
from mt5_monitor.config import MACRO_EVENT_LOOKAHEAD_DAYS, MACRO_REQUEST_TIMEOUT_SECONDS


TRADING_ECONOMICS_PAGES = (
    # TradingEconomics 页面时间以 UTC 输出；后续统一换算成本机时区展示。
    # country 是日志和诊断用的人类可读标识，currency 是后续匹配国家/地区的稳定 key。
    ("china", "CNY", "https://zh.tradingeconomics.com/china/calendar"),
    (
        "united states",
        "USD",
        "https://zh.tradingeconomics.com/united-states/calendar",
    ),
    ("euro area", "EUR", "https://zh.tradingeconomics.com/euro-area/calendar"),
    (
        "united kingdom",
        "GBP",
        "https://zh.tradingeconomics.com/united-kingdom/calendar",
    ),
    ("japan", "JPY", "https://zh.tradingeconomics.com/japan/calendar"),
)
EASTMONEY_FOREX_CALENDAR_URL = "https://forex.eastmoney.com/fc.html"

REQUEST_HEADERS = {
    # 使用常见浏览器 UA，避免部分站点对默认 Python UA 返回简化页或拒绝访问。
    "Accept": "text/html,*/*",
    "User-Agent": "Mozilla/5.0 MT5-Monitor/1.0",
}

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
TIME_24H_RE = re.compile(r"^\d{1,2}:\d{2}$")
# TradingEconomics 的事件行内部嵌套了 table/tr，不能用简单的 </tr> 截断。
# 这里按下一条带 data-country 的顶层事件行切块，避免被内层 tr 提前截断。
TE_ROW_SPLIT_RE = re.compile(r"(?=<tr\b[^>]*\bdata-country=)", re.IGNORECASE)
TE_ATTR_RE = re.compile(
    r"(?P<name>data-country|data-category|data-event)=['\"](?P<value>.*?)['\"]",
    re.IGNORECASE | re.DOTALL,
)
TE_DATE_RE = re.compile(r"class=['\"][^'\"]*(20\d{2}-\d{2}-\d{2})[^'\"]*['\"]")
TE_EVENT_RE = re.compile(
    r"<a[^>]+class=['\"]calendar-event['\"][^>]*>(?P<text>.*?)</a>",
    re.IGNORECASE | re.DOTALL,
)
TE_TIME_RE = re.compile(r"<span[^>]*>\s*(?P<time>\d{1,2}:\d{2}\s+[AP]M)\s*</span>")

EASTMONEY_COUNTRY_TO_CURRENCY = {
    # 东方财富页面直接输出中文国家名；这里映射成统一的货币/地区编码，
    # 供 gold_events.match_event_definition() 做国家维度筛选。
    "美国": "USD",
    "中国": "CNY",
    "英国": "GBP",
    "日本": "JPY",
    "欧盟": "EUR",
    "欧盟27国": "EUR",
    "欧元区": "EUR",
    "欧元区20国": "EUR",
}


class MacroSourceError(Exception):
    """单个宏观日历源失败时抛出的轻量异常。"""

    pass


class _TextExtractor(HTMLParser):
    """把 HTML 中的可见文本抽出来，供结构较简单的网站使用。"""

    def __init__(self):
        super().__init__()
        self.items = []

    def handle_data(self, data):
        text = " ".join(str(data or "").split())
        if text:
            self.items.append(text)


def _request(url):
    """发起只读 HTTP 请求。

    不在这里做重试：宏观日历按小时低频刷新，失败时由上层保留旧缓存；
    过度重试会拖慢客户端启动和刷新体验。
    """
    request = urllib.request.Request(url, headers=REQUEST_HEADERS)
    try:
        with urllib.request.urlopen(
            request,
            timeout=MACRO_REQUEST_TIMEOUT_SECONDS,
        ) as response:
            charset = response.headers.get_content_charset() or "utf-8"
            return response.read().decode(charset, "replace")
    except urllib.error.HTTPError as exc:
        raise MacroSourceError(f"HTTP {exc.code}: {url}") from exc
    except Exception as exc:
        raise MacroSourceError(str(exc)) from exc


def _html_lines(raw_html):
    """将 HTML 转成去空白后的文本数组，适合东方财富这种表格文本页。"""
    parser = _TextExtractor()
    parser.feed(raw_html or "")
    return parser.items


def _strip_tags(value):
    """去除 HTML 标签并合并空白，避免标题里残留 span/a 等标签。"""
    text = re.sub(r"<[^>]+>", "", value or "")
    return " ".join(html.unescape(text).split())


def _to_epoch(value):
    """把带时区的 datetime 统一转成 UTC epoch 秒，便于缓存和跨时区比较。"""
    if not value:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=datetime.timezone.utc)
    return int(value.timestamp())


def _parse_utc_12h(day, time_text):
    """解析 TradingEconomics 的 12 小时制 UTC 时间。"""
    try:
        parsed_time = datetime.datetime.strptime(time_text.upper(), "%I:%M %p").time()
    except ValueError:
        return None
    return datetime.datetime.combine(day, parsed_time, tzinfo=datetime.timezone.utc)


def _parse_china_24h(day, time_text):
    """解析中国站点常见的 24 小时制北京时间。"""
    try:
        parsed_time = datetime.datetime.strptime(time_text, "%H:%M").time()
    except ValueError:
        return None
    return datetime.datetime.combine(
        day,
        parsed_time,
        tzinfo=datetime.timezone(datetime.timedelta(hours=8), "CST"),
    )


def _make_row(title, dt, source, country, release=None):
    """构造所有源共用的最小行结构。

    release 通常保存英文事件 key，title 保存中文标题。后续匹配时会优先使用
    release，避免中文翻译变化导致评级失效。
    """
    epoch = _to_epoch(dt)
    if not epoch:
        return None
    return {
        "release": release or title,
        "title": title,
        "country": country,
        "announcement_datetime": epoch,
        "source": source,
    }


class TradingEconomicsSource:
    """TradingEconomics 中文站解析器。

    这个源是当前主源：覆盖国家多、未来窗口长，而且 HTML 里同时有中文标题
    和英文 data-event。英文 data-event 对后续事件匹配更稳定。
    """

    name = "TradingEconomics"

    def __init__(self, pages=None):
        self.pages = pages or TRADING_ECONOMICS_PAGES

    def fetch(self):
        """并发抓取多个国家/地区页面。

        worker 数固定为最多 3 个，避免刷新时同时打开过多网络连接。即使某个
        国家页面失败，也只记录 warning，其他页面的数据仍可继续使用。
        """
        rows = []
        max_workers = min(3, len(self.pages))
        with ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(self._fetch_page, country, currency, url): url
                for country, currency, url in self.pages
            }
            for future in as_completed(futures):
                try:
                    rows.extend(future.result())
                except Exception as exc:
                    logger.warning(
                        "TradingEconomics page failed: url=%s error=%s",
                        futures[future],
                        exc,
                    )
        return rows

    def _fetch_page(self, country, currency, url):
        """解析单个 TradingEconomics 国家/地区页面。"""
        raw_html = _request(url)
        rows = []
        for block in TE_ROW_SPLIT_RE.split(raw_html):
            opening_end = block.find(">")
            if opening_end < 0 or "data-country" not in block[:opening_end]:
                continue

            attrs = {
                item.group("name").lower(): html.unescape(item.group("value") or "")
                for item in TE_ATTR_RE.finditer(block[: opening_end + 1])
            }
            # body 中保留事件标题、日期、时间等单元格；opening 只用于取 data-* 属性。
            body = block[opening_end + 1 :]
            title_match = TE_EVENT_RE.search(body)
            date_match = TE_DATE_RE.search(body)
            time_match = TE_TIME_RE.search(body)
            if not title_match or not date_match or not time_match:
                continue

            try:
                event_day = datetime.date.fromisoformat(date_match.group(1))
            except ValueError:
                continue

            row = _make_row(
                _strip_tags(title_match.group("text")),
                _parse_utc_12h(event_day, time_match.group("time")),
                self.name,
                currency,
                release=attrs.get("data-event") or "",
            )
            if row:
                row["source_name"] = country
                row["category"] = attrs.get("data-category") or ""
                rows.append(row)
        return rows


class EastmoneyCalendarSource:
    """东方财富财经日历解析器。

    东方财富在中国大陆访问稳定，适合作为 TradingEconomics 的补充源。
    它的页面文本更像“顺序表格”，因此用 HTMLParser 抽文本后按固定位置取值。
    """

    name = "东方财富"

    def fetch(self):
        """抓取东方财富公开日历并转换为统一行结构。"""
        lines = _html_lines(_request(EASTMONEY_FOREX_CALENDAR_URL))
        rows = []

        for index, line in enumerate(lines):
            if not str(line or "").isdigit() or index + 10 >= len(lines):
                continue

            date_text = lines[index + 1]
            time_text = lines[index + 2]
            country_text = lines[index + 3]
            title = lines[index + 4]
            if not ISO_DATE_RE.match(date_text) or not TIME_24H_RE.match(time_text):
                continue

            country = EASTMONEY_COUNTRY_TO_CURRENCY.get(country_text)
            if not country:
                continue

            try:
                event_day = datetime.date.fromisoformat(date_text)
            except ValueError:
                continue

            row = _make_row(
                title,
                _parse_china_24h(event_day, time_text),
                self.name,
                country=country,
            )
            if row:
                row["actual"] = lines[index + 6] if index + 6 < len(lines) else ""
                row["forecast"] = lines[index + 7] if index + 7 < len(lines) else ""
                row["previous"] = lines[index + 8] if index + 8 < len(lines) else ""
                row["impact_source"] = lines[index + 9] if index + 9 < len(lines) else ""
                rows.append(row)
        return rows


class FreeMacroCalendarClient:
    """免费宏观日历聚合客户端。

    调用方只关心 get_calendar() 返回统一 rows；具体哪些源成功、哪些失败，
    由这里统一记录日志。只要至少一个源有数据，就不抛异常。
    """

    def __init__(self, sources=None):
        self.sources = sources or [
            TradingEconomicsSource(),
            EastmoneyCalendarSource(),
        ]

    def get_calendar(self, currency="usd"):
        """获取宏观日历。

        currency 参数保留给未来扩展；当前黄金监控需要多国事件，因此默认抓取
        所有配置源，再由 gold_events.py 按国家和关键词筛选。
        """
        logger.info(
            "Macro calendar fetch start: sources=%s",
            ",".join(source.name for source in self.sources),
        )
        rows, errors = self._fetch_sources(self.sources)

        if not rows and errors:
            raise MacroSourceError("; ".join(errors))
        return {
            "data": rows,
            "errors": errors,
        }

    @staticmethod
    def _fetch_sources(sources):
        """串行抓取源，避免外部站点异常时相互影响。

        TradingEconomics 内部已经按国家做了有限并发；这里保持源级串行，
        更容易从日志定位“哪个源慢/失败”。
        """
        rows = []
        errors = []
        for source in sources:
            started = time.perf_counter()
            logger.info("Macro source start: %s", source.name)
            try:
                source_rows = source.fetch()
                rows.extend(source_rows)
                logger.info(
                    "Macro source ok: %s rows=%s duration_ms=%s",
                    source.name,
                    len(source_rows),
                    int((time.perf_counter() - started) * 1000),
                )
            except Exception as exc:
                errors.append(f"{source.name}: {exc}")
                logger.warning(
                    "Macro source failed: %s duration_ms=%s error=%s",
                    source.name,
                    int((time.perf_counter() - started) * 1000),
                    exc,
                )
        return rows, errors
