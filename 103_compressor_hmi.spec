# -*- mode: python ; coding: utf-8 -*-
import sys
import os

block_cipher = None

# 获取项目路径
project_path = os.path.dirname(os.path.abspath(SPEC))
main_script = os.path.join(project_path, 'main.py')
db_file = os.path.join(project_path, 'compressor_test.db')

a = Analysis(
    [main_script],
    pathex=[project_path],
    binaries=[],
    # 包含数据库文件
    datas=[
        (db_file, '.'),
    ],
    # 隐藏的导入模块
    hiddenimports=[
        'PyQt5',
        'PyQt5.QtCore',
        'PyQt5.QtGui',
        'PyQt5.QtWidgets',
        'PyQt5.QtSvg',
        'PyQt5.QtPrintSupport',
        'pymodbus',
        'pymodbus.client',
        'reportlab',
        'reportlab.lib.pagesizes',
        'reportlab.pdfgen',
        'reportlab.lib.units',
        'reportlab.pdfbase',
        'reportlab.pdfbase.ttfonts',
        'sqlite3',
        'struct',
        'traceback',
        'logging',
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
    name='103压缩机强度测试HMI',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,  # GUI程序，不显示控制台
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
