"""Guard the offline desktop startup path in a fresh Python interpreter."""
import os
from pathlib import Path
import subprocess
import sys


def test_retired_overlay_entry_uses_the_guarded_desktop(monkeypatch):
    from haidou import __main__ as desktop
    from lolhex import __main__ as legacy

    calls = []
    monkeypatch.setattr(desktop, "main", calls.append)
    legacy.main([])
    legacy.main(["--minimized"])
    assert calls == [[], ["--minimized"]]


def test_idle_window_and_demonstration_defer_vision_stack(tmp_path):
    # Other tests load OCR and NumPy at collection time. Only a new process
    # can tell whether an ordinary launch requires those modules.
    app_path = Path(__file__).resolve().parents[1] / "app"
    env = dict(os.environ, HAIDOU_HOME=str(tmp_path), ARAMHEX_HOME=str(tmp_path / "recognition"),
               QT_QPA_PLATFORM="offscreen", PYTHONPATH=str(app_path), PYTHONUTF8="1")
    subprocess.run([sys.executable, "-c", """
import sys
from PySide6.QtWidgets import QApplication
from haidou.paths import initialize
from haidou.controller import Controller
from haidou.ui import MainWindow
from haidou.overlay import GameOverlay

app = QApplication([])
controller = Controller(initialize(), offline=True)
window = MainWindow(controller)
overlay = GameOverlay(controller)
window.show()
window.demo_button.click()
app.processEvents()
loaded = {"cv2", "numpy", "rapidocr", "onnxruntime", "lolhex.vision.ocr", "lolhex.ui.mainwindow",
          "lolhex.ui.autoshot", "lolhex.ui.hotkey", "lolhex.ui.single_instance", "lolhex.ui.buildview",
          "lolhex.ui.herosearch", "lolhex.ui.data_status", "lolhex.patch", "lolhex.crashlog",
          "lolhex.rank"}.intersection(sys.modules)
overlay.close()
window.close()
controller.close()
app.processEvents()
assert not loaded, loaded
"""], cwd=tmp_path, env=env, timeout=45, check=True)
