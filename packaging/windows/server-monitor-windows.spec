# -*- mode: python ; coding: utf-8 -*-

a = Analysis(
    ['packaging/windows/entrypoint.py'],
    pathex=['.'],
    binaries=[],
    datas=[('server_monitor/ui/web/static', 'server_monitor/ui/web/static')],
    hiddenimports=[
        'uvicorn', 'fastapi', 'starlette', 'aiosqlite', 'httpx', 'requests',
        'paramiko', 'cryptography', 'keyring', 'yaml', 'psutil',
        'matplotlib', 'websocket',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['gi', 'Vte', 'Gtk', 'Adw'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='server-monitor',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
)
