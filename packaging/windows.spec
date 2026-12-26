# PyInstaller: one folder with the program, the screens and the local AI engine.  python -m PyInstaller --noconfirm packaging/windows.spec
import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules, copy_metadata
from PyInstaller.utils.win32.versioninfo import FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo

ROOT = Path(SPECPATH).parent
datas = [*copy_metadata("pywhispercpp"), (str(ROOT / "nyenz_agent" / "ui"), "nyenz_agent/ui"), (str(ROOT / "nyenz_agent" / "addon"), "nyenz_agent/addon"), (str(ROOT / "nyenz_agent" / "freefall" / "LICENSE"), "licences/freefall"),
         (str(ROOT / "nyenz_agent" / "ui" / "fonts" / "LICENSE.txt"), "licences/fonts")]
# whisper's own DLLs lie loose beside its module and must stay beside it
import _pywhispercpp
hear = [(str(p), ".") for p in Path(_pywhispercpp.__file__).parent.glob("*.dll") if p.name.startswith(("ggml", "whisper", "vcomp140-", "msvcp140-"))]
assert len(hear) >= 4, hear
a = Analysis([str(ROOT / "app.py")], pathex=[str(ROOT)], datas=datas, binaries=hear,
             hiddenimports=["pystray._win32", "comtypes.stream", "clr", "_pywhispercpp", *collect_submodules("comtypes.gen"), *collect_submodules("nyenz_agent")],
             excludes=["tkinter", "pytest", "ruff", "PyQt5", "PyQt6", "PySide6", "gi"])
pyz = PYZ(a.pure)
# the name Windows shows in Task Manager and in the list of apps that start with it
ver = re.search(r'__version__ = "([^"]+)"', (ROOT / "nyenz_agent" / "__init__.py").read_text(encoding="utf-8"))[1]
nums = (*(int(n) for n in ver.split(".")), 0)
names = {"CompanyName": "Nyenz", "FileDescription": "Nyenz Automation Agent", "ProductName": "Nyenz Automation Agent", "FileVersion": ver, "ProductVersion": ver, "OriginalFilename": "NyenzAgent.exe"}
about = VSVersionInfo(ffi=FixedFileInfo(filevers=nums, prodvers=nums), kids=[
    StringFileInfo([StringTable("040904B0", [StringStruct(k, v) for k, v in names.items()])]), VarFileInfo([VarStruct("Translation", [1033, 1200])])])
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="NyenzAgent", console=False, version=about, icon=str(ROOT / "packaging" / "icons" / "agent.ico"))
# the engine is copied as it is, so its own files stay side by side
engine = [(f"engine/{p.name}", str(p), "DATA") for p in (ROOT / "dist-engine").iterdir()]
coll = COLLECT(exe, a.binaries, a.datas, engine, name="NyenzAgent")
