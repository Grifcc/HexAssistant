# -*- mode: python ; coding: utf-8 -*-
"""Windows distribution. Run via tools/build.ps1, with or without -OneFile."""
import argparse
from pathlib import Path
import sys

from PyInstaller.utils.hooks import collect_data_files, collect_dynamic_libs, copy_metadata

root = Path(SPECPATH).resolve().parent
sys.path.insert(0, str(root / "tools"))
from release_assets import compact_icons, needed_for_haidou, check_inference_backend

parser = argparse.ArgumentParser()
parser.add_argument("layout", choices=["standalone", "portable"])
standalone = parser.parse_args().layout == "standalone"
app = root / "app"
data = app / "lolhex" / "data"
local = app / "haidou"
lib = Path(sys.prefix) / "Lib" / "site-packages"
icon = local / "haidou.ico"
packed = root / "build" / "packed" / "item_icons.json"
compact_icons(data / packed.name, packed)
files = [(str(p), "lolhex/data") for p in data.glob("*.json") if p.name != packed.name]
files += [(str(packed), "lolhex/data"), (str(data / "*.pem"), "lolhex/data"),
          (str(data / "bundled"), "lolhex/data/bundled"), (str(root / "licenses"), "licenses")]
files += [(str(local / n), "haidou")
          for n in ["haidou.ico", "rules.json", "synergies.json", "item_recipes.json", "riotgames.pem"]]
files += [(str(root / n), "licenses") for n in ("LICENSE", "NOTICE.md")]
files += collect_data_files("rapidocr") + copy_metadata("rapidocr") + copy_metadata("onnxruntime")
binaries = [(str(lib / "rapidfuzz.libs" / "*.dll"), "rapidfuzz.libs"),
            (str(lib / "PySide6" / "msvcp140_1.dll"), ".")]
binaries += collect_dynamic_libs("onnxruntime")
a = Analysis(
    [str(root / "run.py")], pathex=[str(app)], binaries=binaries, datas=files,
    # QtNetwork is referenced by the upstream standalone shell only. The
    # personal entry point uses requests, and decodes PNG/JPEG/BMP via OpenCV.
    excludes=["PySide6.QtNetwork", "PIL.AvifImagePlugin", "PIL._avif"],
)
check_inference_backend(a.binaries)
a.binaries = [row for row in a.binaries if needed_for_haidou(row[0])]
a.datas = [row for row in a.datas if needed_for_haidou(row[0])]
pyz = PYZ(a.pure)
name = "HaidouAssistantStandalone" if standalone else "HaidouAssistant"
exe = EXE(
    pyz, a.scripts, *([a.binaries, a.datas] if standalone else []), [],
    name=name, exclude_binaries=not standalone, console=False, upx=False,
    version=str(root / "build" / "windows-version.txt"), icon=[str(icon)],
)
if not standalone:
    coll = COLLECT(exe, a.binaries, a.datas, upx=False, name=name)
