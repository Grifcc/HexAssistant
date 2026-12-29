"""Check what the single-file distribution retains and how its overlay starts."""
from pathlib import Path
from types import SimpleNamespace
import importlib.util
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from haidou.__main__ import _OverlaySession
from lolhex.data.icons import BUNDLED, bundled_icons

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("release_assets", ROOT / "tools" / "release_assets.py")
assets = importlib.util.module_from_spec(spec)
spec.loader.exec_module(assets)


def test_release_icon_aliases_keep_every_payload(tmp_path):
    dst = tmp_path / BUNDLED.name
    assets.compact_icons(BUNDLED, dst)
    assert dst.stat().st_size < BUNDLED.stat().st_size
    assert bundled_icons(dst) == bundled_icons(BUNDLED)


def test_release_filter_preserves_image_io_runtime_and_platforms():
    for path in ("cv2/cv2.pyd", "rapidocr/models/PP-OCRv6_rec_small.onnx",
                 "onnxruntime/capi/onnxruntime_pybind11_state.pyd",
                 "onnxruntime/capi/onnxruntime_providers_shared.dll",
                 "PySide6/plugins/platforms/qwindows.dll", "PySide6/plugins/platforms/qoffscreen.dll",
                 "PySide6/plugins/imageformats/qico.dll", "PySide6/plugins/imageformats/qjpeg.dll",
                 "PySide6/translations/qt_zh_CN.qm", "PySide6/MSVCP140_1.dll"):
        assert assets.needed_for_haidou(path)
    for path in ("cv2/opencv_videoio_ffmpeg500_64.dll", "PySide6/opengl32sw.dll",
                 "rapidocr/models/ch_ppocr_mobile_v2.0_cls_mobile.onnx",
                 "onnxruntime/capi/onnxruntime.dll", "PySide6/translations/qt_de.qm"):
        assert not assets.needed_for_haidou(path.replace("/", chr(92)))


def test_ocr_loads_only_detection_and_recognition(monkeypatch):
    import rapidocr.main as rapid
    import requests
    from lolhex.vision.ocr import OCR

    def unexpected(*args, **kwargs):
        raise AssertionError("OCR must initialize offline without a direction classifier")

    monkeypatch.setattr(rapid, "TextClassifier", unexpected)
    monkeypatch.setattr(requests.Session, "request", unexpected)
    engine = OCR()._engine
    assert not engine.use_cls and getattr(engine, "text_cls", None) is None
    assert engine.text_det.session and engine.text_rec.session


def test_overlay_starts_once_and_timer_sleeps_outside_observation(monkeypatch):
    class Control(QObject):
        changed = Signal()

    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr("haidou.overlay._native_available", lambda: False)
    control = Control()
    control.engine = SimpleNamespace(observing=False, icons=None)
    manager = _OverlaySession(control)
    control.changed.emit()
    assert manager.overlay is None
    try:
        control.engine.observing = True
        control.changed.emit()
        overlay = manager.overlay
        assert overlay and overlay.timer.isActive()
        control.engine.observing = False
        control.changed.emit()
        assert not overlay.timer.isActive()
        control.engine.observing = True
        control.changed.emit()
        assert overlay is manager.overlay and overlay.timer.isActive()
    finally:
        manager.close()
        app.processEvents()
    assert not overlay.timer.isActive()
