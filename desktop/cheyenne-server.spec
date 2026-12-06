# PyInstaller spec for the server that ships inside the desktop app.
# Build with:  pyinstaller --noconfirm --distpath server-dist --workpath server-build cheyenne-server.spec
# (npm run build:server does this). The result is the folder server-dist/cheyenne-server.

import os

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

HERE = os.path.abspath(SPECPATH)
ROOT = os.path.dirname(HERE)

# The optional extras are imported late, inside functions, and load parts of themselves on demand.
hidden = collect_submodules("anthropic") + collect_submodules("websockets") + ["certifi"]
datas = [(os.path.join(ROOT, "web"), "web")]            # the board itself; common.WEB finds it beside the modules
datas += collect_data_files("certifi")                  # CA bundle for machines whose Python finds none
datas += collect_data_files("anthropic")
datas += copy_metadata("anthropic")

a = Analysis(
    [os.path.join(HERE, "server_entry.py")],
    pathex=[ROOT],
    binaries=[],
    datas=datas,
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "playwright", "pyflakes"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="cheyenne-server",
    console=True,              # the shell starts it hidden and reads its output; no window is shown
    upx=False,
    strip=False,
)
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="cheyenne-server")
