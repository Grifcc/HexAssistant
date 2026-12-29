"""Packaging paths and branding without depending on an installed game."""
import os
from pathlib import Path
import subprocess
import sys

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from haidou import paths
from haidou.ui import app_icon


def test_single_file_uses_local_profile_across_relocations(tmp_path, monkeypatch):
    monkeypatch.delenv("HAIDOU_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "本地数据"))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "U盘" / "海斗助手.exe"))
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "_MEI1234"), raising=False)
    monkeypatch.setenv("ARAMHEX_HOME", "wrong")
    home = paths.initialize()
    assert home == tmp_path / "本地数据" / "HaidouAssistant" / "userdata"
    assert home.is_dir() and os.environ["ARAMHEX_HOME"] == str(home / "recognition")
    assert not (tmp_path / "U盘").exists()
    monkeypatch.setattr(sys, "executable", str(tmp_path / "桌面" / "助手.exe"))
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "_MEI9876"))
    assert paths.user_home() == home


def test_folder_build_and_explicit_home_still_work(tmp_path, monkeypatch):
    monkeypatch.delenv("HAIDOU_HOME", raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "本地数据"))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "HaidouAssistant.exe"))
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "_internal"), raising=False)
    assert paths.user_home() == tmp_path / "本地数据" / "HaidouAssistant" / "userdata"
    assert not (tmp_path / "userdata").exists()
    (tmp_path / "portable.flag").touch()
    assert paths.user_home() == tmp_path / "userdata"
    monkeypatch.setenv("HAIDOU_HOME", str(tmp_path / "另存"))
    assert paths.user_home() == tmp_path / "另存"


def test_icon_has_small_and_large_windows_sizes():
    app = QApplication.instance() or QApplication([])
    icon = app_icon()
    assert {16, 20, 24, 32, 40, 48, 64, 96, 128, 256} == {s.width() for s in icon.availableSizes()}
    assert app and not icon.pixmap(32, 32).isNull()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows named mutex")
def test_interactive_guard_is_per_profile_and_precedes_logging(tmp_path):
    from haidou.__main__ import _instance_guard

    with _instance_guard(tmp_path) as first:
        assert first
        with _instance_guard(tmp_path / "other") as other:
            assert other
        with _instance_guard(None) as diagnostic:
            assert diagnostic
        env = dict(os.environ, HAIDOU_HOME=str(tmp_path), QT_QPA_PLATFORM="offscreen")
        subprocess.run([sys.executable, str(Path(__file__).resolve().parents[1] / "run.py"), "--offline"],
                       cwd=tmp_path, env=env, timeout=15, check=True)
        assert not (tmp_path / "haidou.log").exists()
        assert not (tmp_path / "recognition").exists()
    with _instance_guard(tmp_path) as reopened:
        assert reopened
