import os
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files

root = Path(SPECPATH).parent
datas = [(str(root / "config" / "config.example.yaml"), "config")]
datas.append((str(root / "frontend" / "dist"), "frontend_dist"))
# New Transformers releases read this JSON when loading local models.
datas += collect_data_files("kernels")
binaries = [(str(root / "build" / "macos-helper" / "mach_helper"), "app/core")]
hiddenimports = [
    "uvicorn.logging", "uvicorn.loops.auto", "uvicorn.protocols.http.auto",
    "sqlalchemy.ext.asyncio", "aiosqlite", "jieba",
    "passlib.handlers.bcrypt", "Crypto.Cipher.AES",
    "app.core.macos_key_capture",
]
for package in ("chromadb", "sentence_transformers"):
    package_data, package_binaries, package_imports = collect_all(package)
    datas += package_data
    binaries += package_binaries
    hiddenimports += package_imports

analysis = Analysis(
    [str(root / "backend" / "launcher.py")],
    pathex=[str(root / "backend")],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    runtime_hooks=[str(root / "backend" / "package_smoke.py")],
)
pyz = PYZ(analysis.pure)
executable = EXE(
    pyz, analysis.scripts,
    exclude_binaries=True,
    name="Weix",
    console=False,
    codesign_identity=os.environ.get("WEIX_MACOS_SIGNING_IDENTITY") or None,
    entitlements_file=str(root / "scripts" / "macos-entitlements.plist"),
)
collection = COLLECT(executable, analysis.binaries, analysis.datas, name="Weix")
application = BUNDLE(
    collection,
    name="Weix.app",
    bundle_identifier="io.github.zqaini002.weix",
    info_plist={
        "CFBundleShortVersionString": "0.1.0",
        "NSHighResolutionCapable": True,
        "NSAppleEventsUsageDescription": "Weix 需要操作你授权的微信会话以发送回复。",
    },
)
