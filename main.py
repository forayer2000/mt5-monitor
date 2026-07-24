# -*- coding: utf-8 -*-
"""PyInstaller 和源码运行共用的最小入口。"""
from mt5_monitor.app import main


if __name__ == "__main__":
    raise SystemExit(main())
