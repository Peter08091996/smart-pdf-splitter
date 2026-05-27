# -*- mode: python ; coding: utf-8 -*-

from pathlib import Path

project_root = Path(SPECPATH).parent
if project_root.name == "packaging":
    project_root = project_root.parent

a = Analysis(
    [str(project_root / "smart_pdf_splitter_gui.py")],
    pathex=[str(project_root)],
    binaries=[],
    datas=[(str(project_root / "README.md"), ".")],
    hiddenimports=["fitz", "openai"],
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
    name="SmartPDFSplitter",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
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
    name="SmartPDFSplitter",
)
app = BUNDLE(
    coll,
    name="Smart PDF Splitter.app",
    icon=None,
    bundle_identifier="com.local.smartpdfsplitter",
    info_plist={
        "CFBundleDisplayName": "Smart PDF Splitter",
        "CFBundleName": "Smart PDF Splitter",
        "CFBundleShortVersionString": "0.2.0",
        "CFBundleVersion": "0.2.0",
        "NSHighResolutionCapable": "True",
    },
)
