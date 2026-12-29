from __future__ import annotations
import os
import sys
from pathlib import Path

def project_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]

def user_home() -> Path:
    override = os.environ.get("HAIDOU_HOME")
    if override:
        home = Path(override)
    elif getattr(sys, "frozen", False) and Path(sys._MEIPASS).resolve() != project_root() / "_internal":
        # One-file builds unpack to a fresh temporary directory on every run.
        # Keep the EXE movable and allow it to run from a read-only folder.
        local = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
        home = Path(local) / "HaidouAssistant" / "userdata"
    else:
        home = project_root() / "userdata"
    home = home.resolve()
    home.mkdir(parents=True, exist_ok=True)
    return home

def initialize() -> Path:
    home = user_home()
    # AramHex internals use this variable; isolate them from the original app.
    os.environ["ARAMHEX_HOME"] = str(home / "recognition")
    return home
