# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

app_data = [('icon.ico', '.')]
map_image = Path('img') / 'example_map.png'
if not map_image.is_file():
    raise FileNotFoundError(f"Required map image not found: {map_image}")
app_data.append((str(map_image), 'app/img'))
root_certificate = Path('root.crt')
if root_certificate.is_file():
    app_data.append((str(root_certificate), '.'))

a = Analysis(
    ['app/qt_main.py'],
    pathex=['app'],
    binaries=[],
    datas=app_data,
    hiddenimports=[
        'psycopg', 'psycopg_binary', 'psycopg_pool', 'psycopg_pool.pool',
        'psycopg_pool.base', 'keyring.backends.Windows',
        'sqlite3',      # 10.22: the TEST COPY is a local SQLite file
        'qt_test_tools',   # 10.22.1: imported only when TEST TOOLS opens
    ],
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
    a.binaries,
    a.datas,
    [],
    name='LSH',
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
    icon=['icon.ico'],
)
