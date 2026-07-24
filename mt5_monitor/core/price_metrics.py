# -*- coding: utf-8 -*-
"""持仓聚合和风险价格计算。

这里计算卡片中的：
- Buy/Sell 手数和订单数
- 净手
- 当前价格
- 净值为 0 的价格
- 浮亏为 0 的价格

风险价格只在单一交易品种时计算。多品种持仓时，不同合约价格单位不一致，
强行合并会误导用户，因此返回 multi_symbol 状态。
"""
import math


def _safe_float(value, default=0.0):
    """把 MT5 字段安全转成 float。"""
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return default


def _target_price(current_price, value, profit_per_price):
    """根据目标盈亏值反推价格。

    profit_per_price 表示价格变动 1 个单位时，当前净持仓的盈亏变化。若它接近
    0，说明净敞口接近空仓，无法稳定反推风险价格。
    """
    if current_price <= 0 or abs(profit_per_price) < 1e-9:
        return None, "flat"

    target = current_price - (_safe_float(value) / profit_per_price)
    if not math.isfinite(target):
        return None, "unavailable"
    if target <= 0:
        return None, "unreachable"
    return target, "ok"


def _loss_zero_price(current_price, floating_profit, profit_per_price):
    """计算浮亏回到 0 的价格。

    只有当前处于浮亏时才有意义；已经浮盈或 0 浮盈时返回 no_loss。
    """
    floating_profit = _safe_float(floating_profit)
    if floating_profit >= 0:
        return None, "no_loss"
    return _target_price(current_price, floating_profit, profit_per_price)


def _contract_size(symbol, mt5_module, contract_size_cache):
    """读取并缓存合约大小，减少同一品种反复 symbol_info 调用。"""
    if symbol in contract_size_cache:
        return contract_size_cache[symbol]

    try:
        info = mt5_module.symbol_info(symbol)
    except Exception:
        info = None

    size = _safe_float(getattr(info, "trade_contract_size", 0.0), 0.0)
    if size <= 0:
        size = 0.0
    contract_size_cache[symbol] = size
    return size


def _tick_price(symbol, positions, mt5_module):
    """优先从 tick 获取当前价，失败时从持仓的 price_current 兜底。"""
    try:
        tick = mt5_module.symbol_info_tick(symbol)
    except Exception:
        tick = None

    if tick:
        price = _safe_float(getattr(tick, "bid", 0.0), 0.0)
        if price > 0:
            return price

    for position in positions:
        if getattr(position, "symbol", "") == symbol:
            price = _safe_float(getattr(position, "price_current", 0.0), 0.0)
            if price > 0:
                return price

    return 0.0


def _fallback_gold_price(mt5_module):
    """无持仓时仍尽量显示黄金现价。"""
    for symbol in ("XAUUSD", "GOLD", "XAUUSD.g", "XAUUSD.m", "XAUUSD+"):
        try:
            tick = mt5_module.symbol_info_tick(symbol)
        except Exception:
            tick = None
        if tick:
            price = _safe_float(getattr(tick, "bid", 0.0), 0.0)
            if price > 0:
                return price

    try:
        symbols = mt5_module.symbols_get("*XAU*")
    except Exception:
        symbols = None
    if symbols:
        try:
            tick = mt5_module.symbol_info_tick(symbols[0].name)
        except Exception:
            tick = None
        if tick:
            return _safe_float(getattr(tick, "bid", 0.0), 0.0)

    return 0.0


def calculate_position_metrics(
    positions,
    mt5_module,
    equity,
    floating_profit,
    contract_size_cache,
):
    """计算账号持仓相关指标。

    对有盈亏的持仓，优先用“实际 profit / price_delta”反推每价格单位盈亏，
    这样能兼容部分券商合约大小、点值或品种后缀不标准的情况；无法反推时再用
    symbol_info.trade_contract_size 做兜底。
    """
    positions = list(positions or [])
    buy_lots = 0.0
    sell_lots = 0.0
    buy_count = 0
    sell_count = 0
    symbols = set()

    for position in positions:
        volume = _safe_float(getattr(position, "volume", 0.0), 0.0)
        symbol = getattr(position, "symbol", "")
        if symbol:
            symbols.add(symbol)

        if position.type == mt5_module.POSITION_TYPE_BUY:
            buy_lots += volume
            buy_count += 1
        elif position.type == mt5_module.POSITION_TYPE_SELL:
            sell_lots += volume
            sell_count += 1

    net_lots = buy_lots - sell_lots

    if not positions:
        # 空仓时没有风险价格，但仍尝试显示黄金现价，方便监控盘面。
        current_price = _fallback_gold_price(mt5_module)
        return {
            "buy_lots": buy_lots,
            "sell_lots": sell_lots,
            "buy_count": buy_count,
            "sell_count": sell_count,
            "net_lots": net_lots,
            "current_price": current_price,
            "risk_symbol": "",
            "profit_per_price": 0.0,
            "equity_zero_price": 0.0,
            "equity_zero_price_status": "no_position",
            "loss_zero_price": 0.0,
            "loss_zero_price_status": "no_position",
        }

    if len(symbols) != 1:
        # 多品种组合无法用一个价格解释净值/浮亏归零点，直接标记为不可计算。
        first_symbol = getattr(positions[0], "symbol", "")
        return {
            "buy_lots": buy_lots,
            "sell_lots": sell_lots,
            "buy_count": buy_count,
            "sell_count": sell_count,
            "net_lots": net_lots,
            "current_price": _tick_price(first_symbol, positions, mt5_module),
            "risk_symbol": ",".join(sorted(symbols)),
            "profit_per_price": 0.0,
            "equity_zero_price": 0.0,
            "equity_zero_price_status": "multi_symbol",
            "loss_zero_price": 0.0,
            "loss_zero_price_status": "multi_symbol",
        }

    symbol = next(iter(symbols))
    current_price = _tick_price(symbol, positions, mt5_module)
    contract_size = _contract_size(symbol, mt5_module, contract_size_cache)

    fallback_profit_per_price = 0.0
    derived_profit_per_price = 0.0
    derived_signed_lots = 0.0
    missing_signed_lots = 0.0
    derived_count = 0
    for position in positions:
        direction = 0.0
        if position.type == mt5_module.POSITION_TYPE_BUY:
            direction = 1.0
        elif position.type == mt5_module.POSITION_TYPE_SELL:
            direction = -1.0
        volume = _safe_float(getattr(position, "volume", 0.0), 0.0)
        signed_lots = direction * volume
        if contract_size > 0:
            fallback_profit_per_price += signed_lots * contract_size

        open_price = _safe_float(getattr(position, "price_open", 0.0), 0.0)
        position_price = _safe_float(
            getattr(position, "price_current", 0.0), current_price
        )
        price_delta = position_price - open_price
        position_profit = _safe_float(getattr(position, "profit", 0.0), 0.0)
        if abs(price_delta) > 1e-9 and abs(position_profit) > 1e-9:
            # 有价格差和实际盈亏时，用真实盈亏反推点值，比单纯 contract_size 更稳。
            derived_profit_per_price += position_profit / price_delta
            derived_signed_lots += signed_lots
            derived_count += 1
        else:
            missing_signed_lots += signed_lots

    profit_per_price = fallback_profit_per_price
    if derived_count > 0 and abs(derived_profit_per_price) > 1e-9:
        profit_per_price = derived_profit_per_price
        if abs(missing_signed_lots) > 1e-9:
            # 部分持仓刚开仓、盈亏为 0 时无法反推点值，用已反推持仓估算有效合约大小。
            effective_contract_size = 0.0
            if abs(derived_signed_lots) > 1e-9:
                effective_contract_size = (
                    derived_profit_per_price / derived_signed_lots
                )
            if (
                effective_contract_size <= 0
                or not math.isfinite(effective_contract_size)
            ):
                effective_contract_size = contract_size
            if effective_contract_size > 0:
                profit_per_price += missing_signed_lots * effective_contract_size

    if abs(profit_per_price) < 1e-9 and contract_size <= 0 and derived_count == 0:
        return {
            "buy_lots": buy_lots,
            "sell_lots": sell_lots,
            "buy_count": buy_count,
            "sell_count": sell_count,
            "net_lots": net_lots,
            "current_price": current_price,
            "risk_symbol": symbol,
            "profit_per_price": 0.0,
            "equity_zero_price": 0.0,
            "equity_zero_price_status": "missing_contract",
            "loss_zero_price": 0.0,
            "loss_zero_price_status": "missing_contract",
        }

    equity_zero_price, equity_status = _target_price(
        current_price, equity, profit_per_price
    )
    loss_zero_price, loss_status = _loss_zero_price(
        current_price, floating_profit, profit_per_price
    )

    return {
        "buy_lots": buy_lots,
        "sell_lots": sell_lots,
        "buy_count": buy_count,
        "sell_count": sell_count,
        "net_lots": net_lots,
        "current_price": current_price,
        "risk_symbol": symbol,
        "profit_per_price": profit_per_price,
        "equity_zero_price": equity_zero_price or 0.0,
        "equity_zero_price_status": equity_status,
        "loss_zero_price": loss_zero_price or 0.0,
        "loss_zero_price_status": loss_status,
    }
