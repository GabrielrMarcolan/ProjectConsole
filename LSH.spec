# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

app_data = [('icon.ico', '.')]
map_image = Path('img') / 'example_map.png'
if not map_image.is_file():
    raise FileNotFoundError(f"Required map image not found: {map_image}")
app_data.append((str(map_image), 'app/img'))
app_data.append((str(Path('app/systems/dnd5e/data')), 'systems/dnd5e/data'))     # 11.1: the SRD content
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
        # 11.0.0: hosting, the database picker, invite codes, LAN discovery
        'channel', 'invites', 'hosting', 'discovery', 'db_registry', 'copy_dev',
        'qt_databases', 'qt_copy_dev', 'cryptography', 'cryptography.x509',
        'cryptography.hazmat.primitives.asymmetric.rsa',
        # 11.0.0 Phase 2: game systems
        'systems', 'systems.motus', 'systems.dnd5e', 'systems.dnd5e.rules',
        'systems.dnd5e.sheets', 'systems.dnd5e.equipment', 'systems.dnd5e.monsters', 'systems.dnd5e.content', 'systems.dnd5e.combat', 'systems.dnd5e.battle', 'systems.dnd5e.features', 'qt_dnd_content', 'qt_dnd_sheets', 'qt_dnd_lists', 'qt_dnd_battle', 'qt_dnd_bestiary', 'host_repair',
        # 11.0.12: updates from GitHub Releases (imported when LSH opens)
        'github_updates', 'qt_auto_update',
        'process_env',     # 11.0.19: programs LSH starts get their own _MEI folder
        # 12.x: phones
        'db_guard', 'arsenal_icons', 'mobile', 'mobile.phone_invite', 'mobile.sessions', 'mobile.events', 'mobile.config', 'mobile.server', 'mobile.chat', 'mobile.routes', 'mobile.sheets', 'mobile.resources', 'mobile.research', 'mobile.map', 'mobile.battle', 'mobile.documents', 'documents', 'mobile.gm', 'mobile.gm_battle', 'mobile.gm_map', 'mobile.gm_campaign', 'mobile.discord', 'discord_webhooks', 'campaign_gm', 'audit', 'gm_forms', 'map_rules', 'battle_view', 'mobile.runner', 'mobile.control', 'qt_phones', 'aiohttp', 'segno',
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
