# PyInstaller 빌드 설정 (Windows): pyinstaller packaging/EasybuyLabelMaker.spec
from pathlib import Path

root = Path(SPECPATH).parent
a = Analysis(
    [str(root / "run_app.py")],
    pathex=[str(root)],
    datas=[(str(root / "assets"), "assets"), (str(root / "labelmaker" / "templates"), "labelmaker/templates"),
           (str(root / "docs"), "docs")],
    hiddenimports=["zxingcpp", "pypdfium2", "PySide6.QtSvg"],
    excludes=["tkinter"],
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="EasybuyLabelMaker", console=False)
coll = COLLECT(exe, a.binaries, a.datas, name="EasybuyLabelMaker")
