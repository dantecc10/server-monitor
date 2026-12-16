# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['packaging/entrypoint.py'],
    pathex=['.'],
    binaries=[],
    datas=[('server_monitor/ui/web/static', 'server_monitor/ui/web/static')],
    hiddenimports=['gi', 'cairo', 'matplotlib.backends.backend_gtk3agg', 'jaraco', 'jaraco.context', 'jaraco.functools', 'jaraco.classes'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='server-monitor',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='server-monitor',
)
