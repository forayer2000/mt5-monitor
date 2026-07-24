# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['main.py'],
    pathex=[],
    binaries=[],
    datas=[
        ('mt5_monitor/assets/app_icon.ico', 'mt5_monitor/assets'),
        ('mt5_monitor/assets/app_icon.png', 'mt5_monitor/assets'),
    ],
    # NumPy's Cython random module imports secrets dynamically.
    # pathlib depends on urllib.parse at runtime in the frozen executable.
    hiddenimports=[
        'secrets',
        'urllib',
        'urllib.parse',
        'PySide6.QtCore',
        'PySide6.QtGui',
        'PySide6.QtWidgets',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'customtkinter',
        'tkinter',
        'numpy.testing',
        'numpy.tests',
    ],
    noarchive=False,
    # NumPy requires docstrings during initialization, so level 2 is unsafe.
    optimize=1,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='MT5_Monitor',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='mt5_monitor/assets/app_icon.ico',
)
