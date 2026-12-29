from __future__ import annotations

import argparse
import json
import logging
import os
from contextlib import contextmanager
from logging.handlers import RotatingFileHandler
import sys
import time
from pathlib import Path


class _InstanceMutex:
    """Own a single handle, including across a failed update handoff."""

    def __init__(self, home):
        self.handle = self.kernel = None
        if home is None or sys.platform != "win32":
            return
        import ctypes
        import hashlib
        from ctypes import wintypes

        profile = os.path.normcase(home.resolve()).encode("utf-8")
        self.name = "Local\\HaidouAssistant-" + hashlib.sha256(profile).hexdigest()
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.kernel.CreateMutexW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
        self.kernel.CreateMutexW.restype = wintypes.HANDLE
        self.kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
        self.kernel.CloseHandle.restype = wintypes.BOOL

    def acquire(self):
        if self.kernel is None or self.handle:
            return True
        import ctypes
        ctypes.set_last_error(0)
        handle = self.kernel.CreateMutexW(None, False, self.name)
        error = ctypes.get_last_error()
        if not handle:
            if error == 5:  # The same profile may already be open elevated.
                return False
            raise ctypes.WinError(error)
        if error == 183:  # ERROR_ALREADY_EXISTS
            # Never keep a duplicate handle alive during the retry delay.
            self.kernel.CloseHandle(handle)
            return False
        self.handle = handle
        return True

    def release(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


@contextmanager
def _instance_guard(home):
    wait = os.environ.pop("HAIDOU_WAIT_MUTEX", "") == "1"
    mutex = _InstanceMutex(home)
    deadline = time.monotonic() + 10
    while not mutex.acquire():
        remaining = deadline - time.monotonic()
        if not wait or remaining <= 0:
            yield None
            return
        time.sleep(min(0.15, remaining))
    try:
        yield mutex
    finally:
        mutex.release()


def _cleanup_old(path):
    # The previous onefile bootloader may still be removing its _MEI directory.
    for _ in range(32):
        try:
            path.unlink(missing_ok=True)
            return
        except OSError:
            time.sleep(0.25)


def _start_old_cleanup():
    requested = os.environ.pop("HAIDOU_CLEANUP_OLD", "")
    target = Path(sys.executable).resolve()
    if not getattr(sys, "frozen", False) and (not requested or target.stem.lower().startswith("python")):
        return
    # Never take a deletion target directly from the environment.
    backup = target.with_name(target.name + ".old")
    if requested and Path(requested) != backup:
        return
    from threading import Thread
    worker = Thread(target=_cleanup_old, args=(backup,), daemon=True, name="cleanup-old")
    worker.start()
    return worker


def _already_running():
    # Titles are identical across profiles. Avoid activating a different
    # profile's window and dismiss the notice even on an unattended launch.
    from PySide6.QtCore import QTimer
    from PySide6.QtWidgets import QApplication, QMessageBox
    app = QApplication.instance() or QApplication(sys.argv[:1])
    notice = QMessageBox(QMessageBox.Information, "海斗助手", "海斗助手已在使用此数据目录。")
    QTimer.singleShot(1600, notice.accept)
    notice.exec()


class _OverlaySession:
    """Create native windows and the foreground watcher only when requested."""

    def __init__(self, controller):
        self.controller = controller
        self.overlay = None
        controller.changed.connect(self.sync)

    def ensure(self):
        if self.overlay is None:
            from .overlay import GameOverlay
            self.overlay = GameOverlay(self.controller)
        return self.overlay

    def sync(self):
        if self.controller.engine.observing:
            self.ensure().set_active(True)
        elif self.overlay:
            self.overlay.set_active(False)

    def close(self):
        if self.overlay:
            self.overlay.close()


def main(argv=None):
    # The small array operations in the vision stack don't need a BLAS pool.
    # Keep an explicit user override, and leave the system environment alone.
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    parser = argparse.ArgumentParser(description="海斗助手 · 个人研究版")
    parser.add_argument("--offline", action="store_true", help="不连接本机客户端")
    parser.add_argument("--minimized", action="store_true", help=argparse.SUPPRESS)
    tests = parser.add_mutually_exclusive_group()
    tests.add_argument("--self-test", metavar="REPORT", help="离线启动检查并保存 JSON 后退出")
    tests.add_argument("--check-client", metavar="REPORT", help="只读检查本机客户端连接，保存脱敏结果后退出")
    parser.add_argument("--screenshot", metavar="PNG", help="启动检查时保存界面截图")
    args = parser.parse_args(argv)
    if args.check_client:
        if args.offline:
            parser.error("离线模式不能检查客户端连接")
        from . import __version__
        from .providers import LcuProvider
        client = LcuProvider()
        try:
            result = client.connect()
            # Never serialize the provider result itself (contains player IDs).
            report = {"version": __version__, "status": result["status"],
                      "identity_available": bool(result.get("identity")), "message": result["message"]}
            target = Path(args.check_client)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            return 0 if result["status"] == "connected" else 1
        finally:
            client.close()
    if args.self_test:
        Path(args.self_test).parent.mkdir(parents=True, exist_ok=True)
        import requests
        original_request = requests.Session.request
        args.network_used = False

        def block_network(*_args, **_kwargs):
            args.network_used = True
            raise RuntimeError("离线启动检查禁止网络请求")
        requests.Session.request = block_network
    try:
        from .paths import initialize
        home = initialize()
        with _instance_guard(None if args.self_test else home) as mutex:
            if not mutex:
                _already_running()
                return 0
            if not args.self_test:
                _start_old_cleanup()
            return _run_desktop(args, home, mutex)
    finally:
        if args.self_test:
            requests.Session.request = original_request


def _run_desktop(args, home, mutex):
    handler = RotatingFileHandler(home / "haidou.log", maxBytes=2_000_000, backupCount=2, encoding="utf-8")
    logging.basicConfig(handlers=[handler], level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    from PySide6.QtCore import QTimer
    from PySide6.QtGui import QFont, QFontDatabase
    from PySide6.QtWidgets import QApplication, QMessageBox
    from lolhex.vision.window import enable_dpi_awareness
    enable_dpi_awareness()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("海斗助手")
    app.setOrganizationName("HaidouPersonal")
    fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
    if not QFontDatabase.families():
        for font in (fonts / "msyh.ttc", fonts / "msyhbd.ttc"):
            if font.exists():
                QFontDatabase.addApplicationFont(str(font))
    app.setFont(QFont("Microsoft YaHei UI", 10))
    controller = overlay = None
    try:
        from .controller import Controller
        from .ui import MainWindow, app_icon
        controller = Controller(home, offline=args.offline or bool(args.self_test))
        controller.release_mutex = mutex.release
        controller.reacquire_mutex = mutex.acquire
        app.setWindowIcon(app_icon())
        window = MainWindow(controller)
        overlay = _OverlaySession(controller)
        if args.minimized and not args.self_test:
            window.showMinimized()
        else:
            window.show()
        if not controller.offline and not args.self_test:
            QTimer.singleShot(300, controller.connect_at_startup)
            QTimer.singleShot(1500, controller.check_data_at_startup)
        app.aboutToQuit.connect(controller.close)
        if overlay:
            app.aboutToQuit.connect(overlay.close)
        if args.self_test:
            def check():
                try:
                    deferred_modules = sorted({"cv2", "numpy", "onnxruntime", "rapidocr"}.difference(sys.modules))
                    assert overlay.overlay is None
                    controller.set_hero("1")
                    choices = sorted(controller.catalog.augments("1"), key=lambda r: -r["games"])[:3]
                    controller.set_offer([r["id"] for r in choices])
                    snapshot = controller.snapshot()
                    assert len(snapshot["heroes"]) >= 100
                    assert len(snapshot["evaluation"]["slots"]) == 3
                    assert snapshot["equipment"]
                    icon_sizes = sorted(size.width() for size in window.windowIcon().availableSizes())
                    assert {16, 32, 48, 256}.issubset(icon_sizes), icon_sizes
                    # Render a known label locally and run the actual bundled
                    # ONNX models; this is a packaging check, not a game test.
                    from PIL import Image, ImageDraw, ImageFont
                    import numpy as np
                    from lolhex.vision.ocr import OCR
                    from lolhex.vision.matcher import implementation
                    assert implementation() == "cpp", "名称匹配未启用 C++ 加速"
                    test_image = Image.new("RGB", (640, 100), "white")
                    ImageDraw.Draw(test_image).text((20, 15), "海克斯强化 珠光护手", fill="black",
                        font=ImageFont.truetype(str(fonts / "msyh.ttc"), 42))
                    ocr = OCR.get()
                    assert getattr(ocr._engine, "text_cls", None) is None, "不应初始化方向分类器"
                    lines = ocr.detect(np.asarray(test_image)[:, :, ::-1].copy(), max_upscale=1.0)
                    recognized = " ".join(line.text for line in lines)
                    assert "珠光护手" in recognized, recognized
                    # A narrow, in-memory crop without the 16:9 game layout.
                    crop = Image.new("RGB", (690, 170), "#13273e")
                    draw = ImageDraw.Draw(crop)
                    font = ImageFont.truetype(str(fonts / "msyh.ttc"), 28)
                    for i, name in enumerate(("尤里卡", "巫师式思考", "珠光护手")):
                        x = i * 230
                        draw.rectangle((x + 6, 6, x + 224, 164), outline="#ffd994")
                        draw.text((x + 115, 36), name, font=font, anchor="mm", fill="#f3f8ff")
                    crop_slots = controller.scan_frame(np.asarray(crop)[:, :, ::-1].copy())
                    assert crop_slots == ["1030", "1097", "1048"], crop_slots
                    overlay.ensure()
                    overlay.sync()
                    window._preview_overlay()
                    panel = window._preview
                    assert panel is not None
                    panel.offer_buttons[0].click()
                    assert len(panel.controller.session.snapshot()["confirmed_augments"]) == 1
                    assert not controller.session.snapshot()["confirmed_augments"]
                    window._close_preview()
                    window.demo_button.click()
                    demo = window.demo_cards.evaluation
                    coverage = demo["rule_coverage"]
                    assert len(demo["slots"]) == 3
                    if coverage["enabled"]:
                        assert demo["slots"][0]["rule_priority"] > 0, "联动规则未加载"
                    window.demo_apply.click()
                    plain = window.demo_cards.evaluation
                    assert not plain["slots"][0]["rule_reasons"]
                    window.demo_apply.click()
                    assert not controller.session.snapshot()["confirmed_augments"]
                    app.processEvents()
                    if args.screenshot:
                        Path(args.screenshot).parent.mkdir(parents=True, exist_ok=True)
                        window.grab().save(str(Path(args.screenshot).resolve()))
                    assert not args.network_used, "离线启动检查中有网络请求被拦截"
                    report = {"ok": True, "version": snapshot["version"], "data": snapshot["data"],
                              "heroes": len(snapshot["heroes"]), "augments": len(snapshot["augment_choices"]),
                              "recommendations": len(snapshot["equipment"]), "network_used": args.network_used,
                              "deferred_at_startup": deferred_modules,
                              "ocr_smoke": recognized, "crop_slots": crop_slots,
                              "overlay_created": True, "icon_sizes": icon_sizes,
                              "synergy_pairs": coverage["augment_synergies"],
                              "synergy_reason": demo["slots"][0]["context_hint"],
                              "rating_preview": [row["grade"] for row in demo["slots"]],
                              "demo_best_before_after": [plain["best_index"], demo["best_index"]],
                              "matcher_backend": implementation(), "preview_pick_isolated": True}
                    Path(args.self_test).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
                    app.exit(0)
                except Exception as exc:
                    logging.exception("Startup check failed")
                    Path(args.self_test).write_text(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), encoding="utf-8")
                    app.exit(1)
            QTimer.singleShot(250, check)
        return app.exec()
    except Exception as exc:
        logging.exception("Application startup failed")
        if args.self_test:
            Path(args.self_test).write_text(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False), encoding="utf-8")
        else:
            QMessageBox.critical(None, "海斗助手启动失败", f"{exc}\n\n日志：{home / 'haidou.log'}")
        return 1
    finally:
        if overlay:
            overlay.close()
        if controller:
            controller.close()


if __name__ == "__main__":
    raise SystemExit(main())
