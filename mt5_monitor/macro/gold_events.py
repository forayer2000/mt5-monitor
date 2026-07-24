# -*- coding: utf-8 -*-
"""黄金相关宏观事件定义和匹配规则。

外部日历源会返回大量经济事件，本文件只保留与黄金波动关联较强的事件：
美国通胀/就业/利率/ISM，欧洲央行和欧元区通胀，中国通胀/PMI/经济运行，
英国和日本的少量强相关央行/通胀/增长事件。

影响力分数含义：
- 95 及以上：极高，通常会直接影响美元利率预期或黄金核心波动。
- 85-94：高，通常对美元指数、实际利率或风险偏好有明显影响。
- 85 以下：关注，作为辅助风险提示展示。
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class GoldEventDefinition:
    """单个黄金相关事件的展示和评级定义。"""

    indicator: str
    title_cn: str
    impact: int
    category_cn: str
    reason_cn: str
    group: str
    group_title_cn: str
    group_rank: int = 100

    @property
    def impact_label(self):
        if self.impact >= 95:
            return "极高"
        if self.impact >= 85:
            return "高"
        return "关注"


def event(
    indicator,
    title,
    impact,
    category,
    reason,
    group,
    group_title=None,
    rank=100,
):
    """创建 GoldEventDefinition 的便捷函数。"""
    return GoldEventDefinition(
        indicator=indicator,
        title_cn=title,
        impact=impact,
        category_cn=category,
        reason_cn=reason,
        group=group,
        group_title_cn=group_title or title,
        group_rank=rank,
    )


GOLD_EVENT_DEFINITIONS = {
    # Fed policy: direct rate and USD/yield repricing.
    "policy_rate": event(
        "policy_rate",
        "美联储利率决议",
        100,
        "美联储",
        "直接影响美元利率预期和黄金贴现压力",
        "fed_rate",
        "美联储利率决议",
        1,
    ),
    "policy_rate_target_lower": event(
        "policy_rate_target_lower",
        "美联储目标利率下限",
        98,
        "美联储",
        "利率区间变化会直接重定价美元和美债收益率",
        "fed_rate",
        "美联储利率决议",
        2,
    ),

    # Inflation: the strongest scheduled driver for real rates.
    "inflation": event(
        "inflation",
        "美国 CPI",
        100,
        "通胀",
        "影响实际利率、降息预期和避险定价",
        "cpi",
        "美国 CPI / 核心 CPI",
        2,
    ),
    "core_inflation": event(
        "core_inflation",
        "美国核心 CPI",
        100,
        "通胀",
        "剔除波动项后更能影响美联储路径",
        "cpi",
        "美国 CPI / 核心 CPI",
        1,
    ),
    "inflation_mom": event(
        "inflation_mom",
        "美国 CPI 月率",
        95,
        "通胀",
        "短期通胀动能会影响金价波动",
        "cpi",
        "美国 CPI / 核心 CPI",
        3,
    ),
    "core_inflation_mom": event(
        "core_inflation_mom",
        "美国核心 CPI 月率",
        96,
        "通胀",
        "核心月率最容易触发实际利率预期快速修正",
        "cpi",
        "美国 CPI / 核心 CPI",
        1,
    ),
    "pce": event(
        "pce",
        "美国 PCE 物价指数",
        98,
        "通胀",
        "美联储重点关注的通胀指标",
        "pce",
        "美国 PCE 通胀",
        2,
    ),
    "core_pce": event(
        "core_pce",
        "美国核心 PCE",
        100,
        "通胀",
        "美联储核心通胀锚",
        "pce",
        "美国 PCE 通胀",
        1,
    ),
    "pce_mom": event(
        "pce_mom",
        "美国 PCE 月率",
        92,
        "通胀",
        "反映月度通胀动能",
        "pce",
        "美国 PCE 通胀",
        3,
    ),
    "ppi": event(
        "ppi",
        "美国 PPI",
        88,
        "通胀",
        "上游通胀会传导到 CPI/PCE 预期",
        "ppi",
        "美国 PPI",
        1,
    ),
    "ppi_mom": event(
        "ppi_mom",
        "美国 PPI 月率",
        86,
        "通胀",
        "上游价格月度动能会影响通胀预期",
        "ppi",
        "美国 PPI",
        2,
    ),

    # Labor market: NFP day is one of the strongest gold volatility windows.
    "non_farm_payrolls": event(
        "non_farm_payrolls",
        "美国非农就业",
        100,
        "就业",
        "直接影响美元、利率预期和风险偏好",
        "nfp",
        "美国非农就业",
        1,
    ),
    "employment": event(
        "employment",
        "美国就业人数",
        95,
        "就业",
        "就业总量会影响美联储政策路径",
        "nfp",
        "美国非农就业",
        2,
    ),
    "unemployment": event(
        "unemployment",
        "美国失业率",
        95,
        "就业",
        "就业冷暖会改变降息预期",
        "nfp",
        "美国非农就业",
        3,
    ),
    "average_hourly_earnings": event(
        "average_hourly_earnings",
        "美国平均时薪",
        90,
        "就业",
        "工资压力影响通胀和利率预期",
        "nfp",
        "美国非农就业",
        4,
    ),
    "adp_employment": event(
        "adp_employment",
        "美国 ADP 就业",
        85,
        "就业",
        "民间就业预期会提前影响非农交易情绪",
        "adp",
        "美国 ADP 就业",
        1,
    ),
    "wages": event(
        "wages",
        "美国工资",
        90,
        "就业",
        "工资压力会影响服务通胀预期",
        "nfp",
        "美国非农就业",
        5,
    ),
    "initial_jobless_claims": event(
        "initial_jobless_claims",
        "美国初请失业金",
        85,
        "就业",
        "高频就业压力指标",
        "jobless_claims",
        "美国初请失业金",
        1,
    ),
    "job_openings": event(
        "job_openings",
        "美国 JOLTS 职位空缺",
        85,
        "就业",
        "劳动力需求影响工资和政策预期",
        "jolts",
        "美国 JOLTS 职位空缺",
        1,
    ),

    # Growth and demand: secondary, but still relevant when surprises are large.
    "retail_sales": event(
        "retail_sales",
        "美国零售销售",
        85,
        "消费",
        "消费韧性会影响美元、收益率和降息预期",
        "retail_sales",
        "美国零售销售",
        1,
    ),
    "gdp": event(
        "gdp",
        "美国 GDP",
        85,
        "增长",
        "增长强弱影响美元与实际利率",
        "gdp",
        "美国 GDP",
        1,
    ),
    "gdp_growth_qoq_saar": event(
        "gdp_growth_qoq_saar",
        "美国 GDP 季率年化",
        85,
        "增长",
        "经济增长修正会影响利率路径",
        "gdp",
        "美国 GDP",
        2,
    ),
    "gdp_growth_q4_yoy": event(
        "gdp_growth_q4_yoy",
        "美国 GDP 年率",
        85,
        "增长",
        "经济增长趋势会影响美元和实际利率",
        "gdp",
        "美国 GDP",
        3,
    ),

    # Activity surveys and global policy events with strong spillover to USD/rates.
    "ism_manufacturing": event(
        "ism_manufacturing",
        "美国 ISM 制造业",
        86,
        "景气",
        "制造业景气会影响美元、风险偏好和收益率预期",
        "ism",
        "美国 ISM",
        1,
    ),
    "ism_services": event(
        "ism_services",
        "美国 ISM 服务业",
        88,
        "景气",
        "服务业景气和价格分项会影响通胀与利率预期",
        "ism",
        "美国 ISM",
        2,
    ),
    "fed_speech": event(
        "fed_speech",
        "美联储讲话",
        86,
        "美联储",
        "主席级讲话可能改变美元利率预期",
        "fed_speech",
        "美联储讲话",
        1,
    ),
    "fomc_minutes": event(
        "fomc_minutes",
        "美联储会议纪要",
        92,
        "美联储",
        "会议纪要会影响市场对后续利率路径的理解",
        "fed_minutes",
        "美联储会议纪要",
        1,
    ),
    "ecb_rate": event(
        "ecb_rate",
        "欧洲央行利率",
        90,
        "央行",
        "欧元利率重定价会影响美元指数和黄金避险定价",
        "ecb_rate",
        "欧洲央行利率",
        1,
    ),
    "ecb_speech": event(
        "ecb_speech",
        "欧洲央行讲话",
        85,
        "央行",
        "欧洲央行政策口径会通过美元指数间接影响黄金",
        "ecb_speech",
        "欧洲央行讲话",
        1,
    ),
    "ecb_minutes": event(
        "ecb_minutes",
        "欧洲央行会议纪要",
        86,
        "央行",
        "会议纪要会影响欧元利率预期，并通过美元指数间接影响黄金",
        "ecb_minutes",
        "欧洲央行会议纪要",
        1,
    ),
    "eurozone_hicp": event(
        "eurozone_hicp",
        "欧元区通胀",
        86,
        "通胀",
        "欧元区通胀会影响欧元利率和美元指数",
        "euro_hicp",
        "欧元区通胀",
        1,
    ),
    "china_pmi": event(
        "china_pmi",
        "中国 PMI",
        85,
        "景气",
        "中国需求预期会影响大宗商品和避险情绪",
        "china_pmi",
        "中国 PMI",
        1,
    ),
    "china_cpi": event(
        "china_cpi",
        "中国 CPI",
        82,
        "通胀",
        "中国通胀会影响大宗商品需求和政策预期",
        "china_inflation",
        "中国通胀",
        1,
    ),
    "china_ppi": event(
        "china_ppi",
        "中国 PPI",
        82,
        "通胀",
        "中国出厂价格会影响全球商品和通胀预期",
        "china_inflation",
        "中国通胀",
        2,
    ),
    "china_activity": event(
        "china_activity",
        "中国经济运行",
        84,
        "增长",
        "中国增长和需求预期会影响大宗商品与避险情绪",
        "china_activity",
        "中国经济运行",
        1,
    ),
    "boe_rate": event(
        "boe_rate",
        "英国央行利率",
        85,
        "央行",
        "英镑利率变化会通过美元指数和全球利率预期间接影响黄金",
        "boe_rate",
        "英国央行利率",
        1,
    ),
    "boe_speech": event(
        "boe_speech",
        "英国央行讲话",
        82,
        "央行",
        "英国央行口径会影响全球利率预期和美元指数",
        "boe_speech",
        "英国央行讲话",
        1,
    ),
    "uk_cpi": event(
        "uk_cpi",
        "英国 CPI",
        85,
        "通胀",
        "英国通胀会影响英镑利率和美元指数",
        "uk_cpi",
        "英国 CPI",
        1,
    ),
    "uk_gdp": event(
        "uk_gdp",
        "英国 GDP",
        80,
        "增长",
        "英国增长数据会影响全球风险偏好和主要货币定价",
        "uk_gdp",
        "英国 GDP",
        1,
    ),
    "uk_retail_sales": event(
        "uk_retail_sales",
        "英国零售",
        80,
        "消费",
        "英国消费数据会影响英镑和欧洲风险情绪",
        "uk_retail",
        "英国零售",
        1,
    ),
    "boj_rate": event(
        "boj_rate",
        "日本央行利率",
        85,
        "央行",
        "日元和全球利率波动可能传导到黄金",
        "boj_rate",
        "日本央行利率",
        1,
    ),
}


def get_event_definition(indicator):
    """按稳定 indicator 精确查找事件定义。"""
    return GOLD_EVENT_DEFINITIONS.get(str(indicator or "").lower())


def _norm(value):
    """归一化标题，便于做宽松关键词匹配。"""
    return " ".join(str(value or "").lower().replace("/", " ").split())


def match_event_definition(title, country=None):
    """按标题和国家/地区宽松匹配事件定义。

    调用顺序通常是先匹配英文 release/data-event，再匹配中文 title。这样可以兼顾
    TradingEconomics 的稳定英文 key 和东方财富等中文标题源。
    """
    text = _norm(title)
    country = str(country or "").upper()

    if not text:
        return None
    if country and country not in {"USD", "EUR", "CNY", "JPY", "GBP"}:
        return None

    if country == "EUR":
        if (
            "accounts" in text
            or "minutes" in text
            or "会议纪要" in text
        ) and ("ecb" in text or "欧洲央行" in text):
            return get_event_definition("ecb_minutes")
        if ("ecb" in text or "欧洲央行" in text) and (
            "rate decision" in text
            or "interest rate decision" in text
            or "deposit facility rate" in text
            or "marginal lending rate" in text
            or "利率决议" in text
        ):
            return get_event_definition("ecb_rate")
        if "lagarde" in text or "ecb president" in text or "欧洲央行" in text and "讲话" in text:
            return get_event_definition("ecb_speech")
        if (
            "hicp" in text
            or "cpi" in text
            or "inflation" in text
            or "消费者价格" in text
            or "通胀" in text
        ):
            return get_event_definition("eurozone_hicp")
        return None

    if country == "CNY":
        if (
            "national economic performance" in text
            or "gdp" in text
            or "economic activity" in text
            or "industrial production" in text
            or "retail sales" in text
            or "经济运行" in text
        ):
            return get_event_definition("china_activity")
        if "pmi" in text:
            return get_event_definition("china_pmi")
        if (
            "cpi" in text
            or "inflation rate" in text
            or "consumer price" in text
            or "居民消费价格" in text
            or "消费者价格" in text
        ):
            return get_event_definition("china_cpi")
        if (
            "ppi" in text
            or "producer prices" in text
            or "producer price" in text
            or "工业生产者" in text
            or "生产者价格" in text
        ):
            return get_event_definition("china_ppi")
        return None

    if country == "JPY":
        if ("boj" in text or "日本央行" in text) and (
            "rate" in text or "policy" in text or "利率" in text or "货币政策" in text
        ):
            return get_event_definition("boj_rate")
        return None

    if country == "GBP":
        if "boe" in text or "bank of england" in text or "mpc" in text or "英国央行" in text:
            if "speak" in text or "speech" in text or "gov bailey" in text or "讲话" in text:
                return get_event_definition("boe_speech")
            if "rate" in text or "summary" in text or "minutes" in text or "利率" in text:
                return get_event_definition("boe_rate")
        if "cpi" in text or "inflation" in text or "消费者价格" in text or "通胀" in text:
            return get_event_definition("uk_cpi")
        if "retail sales" in text or "零售销售" in text:
            return get_event_definition("uk_retail_sales")
        if "gdp" in text or "国内生产总值" in text:
            return get_event_definition("uk_gdp")
        return None

    if (
        "fomc minutes" in text
        or "meeting minutes" in text
        or "会议纪要" in text and ("fomc" in text or "联邦公开市场委员会" in text)
    ):
        return get_event_definition("fomc_minutes")
    if (
        "fomc" in text
        and "member" not in text
        and ("rate decision" in text or "interest rate decision" in text)
    ):
        return get_event_definition("policy_rate")
    if (
        "federal funds" in text
        or "fed rate" in text
        or "rate decision" in text
        or "美联储" in text and ("利率" in text or "议息" in text)
    ):
        return get_event_definition("policy_rate")
    if "fed chairman" in text or "fed chair" in text or "美联储" in text and "讲话" in text:
        return get_event_definition("fed_speech")

    if "adp" in text and ("employment" in text or "就业" in text):
        return get_event_definition("adp_employment")
    if (
        "non-farm" in text
        or "nonfarm" in text
        or "employment situation" in text
        or "非农" in text
    ):
        return get_event_definition("non_farm_payrolls")
    if "average hourly earnings" in text or "平均时薪" in text:
        return get_event_definition("average_hourly_earnings")
    if "unemployment rate" in text or "失业率" in text:
        return get_event_definition("unemployment")
    if "jobless claims" in text or "unemployment claims" in text or "初请失业" in text:
        return get_event_definition("initial_jobless_claims")
    if "jolts" in text or "job openings" in text or "职位空缺" in text:
        return get_event_definition("job_openings")

    if (
        "producer price index" in text
        or "producer prices" in text
        or "producer price" in text
        or " ppi" in f" {text}"
        or "生产者价格" in text
    ):
        return get_event_definition("ppi")
    if (
        "consumer price index" in text
        or "inflation rate" in text
        or " cpi" in f" {text}"
        or "消费者价格" in text
    ):
        if "core" in text or "核心" in text:
            return get_event_definition("core_inflation")
        return get_event_definition("inflation")
    if "personal income and outlays" in text or "core pce" in text or " pce" in f" {text}":
        return get_event_definition("core_pce")

    if (
        ("retail sales" in text or "retail and food services" in text or "零售销售" in text)
        and "redbook" not in text
        and "红皮书" not in text
    ):
        return get_event_definition("retail_sales")
    if "gross domestic product" in text or " gdp" in f" {text}" or "国内生产总值" in text:
        return get_event_definition("gdp")
    if "ism manufacturing" in text or "ism:制造业" in text or "供应管理协会(ism):制造业" in text:
        return get_event_definition("ism_manufacturing")
    if (
        "ism services" in text
        or "ism service" in text
        or "ism:服务业" in text
        or "供应管理协会(ism):服务业" in text
    ):
        return get_event_definition("ism_services")
    return None
