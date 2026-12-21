# PyInstaller build of RadioDeck as a standalone program (no Python needed).
#   pip install -r requirements.txt pyinstaller
#   pyinstaller packaging/radiodeck.spec --noconfirm      ->  dist/RadioDeck/RadioDeck(.exe)
# On Windows this is a windowed program (no console). GitHub Actions builds it: .github/workflows/build.yml
import os
import sys

from PyInstaller.utils.hooks import collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))
WIN = sys.platform.startswith("win")

hidden = collect_submodules("radiodeck")
if WIN:
    hidden += ["pystray._win32", "webview.platforms.edgechromium", "webview.platforms.winforms"]

a = Analysis(
    [os.path.join(ROOT, "run.py")],
    pathex=[ROOT],
    datas=[
        (os.path.join(ROOT, "radiodeck", "templates"), os.path.join("radiodeck", "templates")),
        (os.path.join(ROOT, "radiodeck", "static"), os.path.join("radiodeck", "static")),
        (os.path.join(ROOT, "packaging", "icons"), os.path.join("packaging", "icons")),
        (os.path.join(ROOT, "VERSION"), "."),
    ],
    hiddenimports=hidden,
    excludes=["tkinter", "matplotlib", "numpy", "pytest"],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name="RadioDeck",
    console=False,                       # no black console window
    icon=os.path.join(ROOT, "packaging", "icons", "radiodeck.ico"),
    upx=False,
)
coll = COLLECT(exe, a.binaries, a.datas, name="RadioDeck", upx=False)
