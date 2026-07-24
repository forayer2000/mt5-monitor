# MT5 Monitor

[中文](#中文说明) · [English](#english)

MT5 Monitor is an open-source Windows desktop application for monitoring
multiple locally installed MetaTrader 5 terminals. It presents account equity,
profit and loss, position exposure, historical performance, risk-price
estimates, and macro-event context in one interface.

The application reads data from local MT5 terminals. Account caches, settings,
logs, terminal paths, and trading data are runtime files and are intentionally
excluded from this repository.

## Features

- Discover and monitor multiple local MetaTrader 5 terminals
- Account balance, equity, floating P/L, and realized-performance summaries
- BUY/SELL exposure, lot totals, and position counts
- History aggregation and spreadsheet export
- Risk-price estimates for monitoring purposes
- Macro-economic event calendar
- Local-first desktop operation

## Requirements

- Windows 10 or Windows 11
- Python 3.11
- One or more installed MetaTrader 5 terminals

## Run from source

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python main.py
```

MetaTrader 5 terminals must already be installed and configured by the user.
The application does not include broker credentials or terminal data.

## Build

```powershell
python -m PyInstaller --noconfirm MT5_Monitor.spec
```

## Privacy and security

Do not commit `data_cache.json`, `settings.json`, logs, terminal directories,
credentials, account exports, or screenshots containing account information.
The included `.gitignore` excludes the standard runtime artifacts.

Please report security issues according to [SECURITY.md](SECURITY.md).

## Disclaimer

This project is an independent monitoring utility and is not affiliated with,
endorsed by, or sponsored by MetaQuotes Ltd. or any broker. It does not provide
investment advice. Risk-price estimates and displayed values are informational
only and must not be used as the sole basis for trading decisions. Users are
responsible for verifying all information in their own terminal.

MetaTrader and MetaTrader 5 are trademarks of their respective owner.

## 中文说明

MT5 Monitor 是一款面向 Windows 的开源桌面监控工具，用于统一查看本机安装的
多个 MetaTrader 5 终端。它可以展示账户余额、净值、浮动盈亏、持仓敞口、
历史业绩、风险价格估算及宏观事件信息。

### 主要功能

- 自动发现并监控多个本地 MT5 终端
- 汇总余额、净值、浮动盈亏与历史平仓表现
- 展示 BUY/SELL 手数、方向敞口及持仓数量
- 历史数据汇总与表格导出
- 仅供监控参考的风险价格估算
- 宏观经济事件日历
- 本地优先运行，不上传交易账户数据

### 隐私说明

运行过程中产生的账号缓存、设置、日志、终端路径和交易数据不属于开源代码，
不得提交到公开仓库。项目的 `.gitignore` 已默认排除这些文件。

### 风险声明

本项目与 MetaQuotes Ltd. 及任何经纪商均无隶属、授权或背书关系，不构成投资
建议。所有风险价格和监控数据仅供参考，使用者必须以自己的交易终端为准。

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[MIT](LICENSE) © 2026 Foray

## English

The English project overview and instructions appear at the beginning of this
document.
