# PyInstaller: one folder with the program, the screens and the local AI engine.  python -m PyInstaller --noconfirm packaging/windows.spec
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent
datas = [(str(ROOT / "nyenz_agent" / "ui"), "nyenz_agent/ui"), (str(ROOT / "nyenz_agent" / "freefall" / "LICENSE"), "licences/freefall"),
         (str(ROOT / "nyenz_agent" / "ui" / "fonts" / "LICENSE.txt"), "licences/fonts")]
a = Analysis([str(ROOT / "app.py")], pathex=[str(ROOT)], datas=datas,
             hiddenimports=["pystray._win32", "comtypes.stream", "clr", *collect_submodules("comtypes.gen"), *collect_submodules("nyenz_agent")],
             excludes=["tkinter", "pytest", "ruff", "numpy", "PyQt5", "PyQt6", "PySide6", "gi"])
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="NyenzAgent", console=False, icon=str(ROOT / "packaging" / "icons" / "agent.ico"))
# the engine is copied as it is, so its own files stay side by side
engine = [(f"engine/{p.name}", str(p), "DATA") for p in (ROOT / "dist-engine").iterdir()]
coll = COLLECT(exe, a.binaries, a.datas, engine, name="NyenzAgent")
