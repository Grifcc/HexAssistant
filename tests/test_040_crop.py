"""Manual image analysis, using the bundled name matcher and in-memory PNGs."""
import os
import tempfile
from types import SimpleNamespace
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
import pytest
from PySide6.QtWidgets import QApplication

from haidou.controller import Controller
from lolhex.vision.detector import AugmentDetector
from lolhex.vision.ocr import OCR, TextLine


@pytest.fixture
def controller(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    c = Controller(tmp_path, offline=True)
    c.timer.stop()
    yield c
    c.close()
    c.executor.shutdown(wait=True, cancel_futures=True)
    c.repo.close()
    app.processEvents()


def _line(text, x, y, score=.99, height=24):
    return TextLine(text, score, (x - 40, y, x + 40, y + height))


def _recognition(monkeypatch, lines, offer=None):
    full = Mock(return_value=offer)
    ocr = Mock()
    ocr.detect.return_value = lines
    monkeypatch.setattr(AugmentDetector, "scan_full", full)
    monkeypatch.setattr(OCR, "get", lambda: ocr)
    return full, ocr.detect


def test_three_card_clipboard_falls_back_in_memory(controller, tmp_path, monkeypatch):
    frame = np.zeros((160, 600, 3), np.uint8)
    for i in range(3):
        x = 200 * i
        cv2.rectangle(frame, (x + 8, 8), (x + 192, 152), (40, 100, 200), 2)
    encoded, data = cv2.imencode(".png", frame)
    assert encoded
    full, detect = _recognition(monkeypatch, [
        _line("珠光护手", 500, 17), _line("选择一个强化符文", 295, 1),
        _line("巫师式思考", 300, 24), _line("尤里卡", 100, 21),
        _line("炼狱龙魂", 97, 95, height=12), _line("急救用具", 200, 77, score=.25),
    ])
    expected = ["1030", "1097", "1048"]
    assert controller.scan_frame(frame) == expected

    def inline(key, work, done):
        assert key == "scan"
        done(work(), None)

    def no_file(*args, **kwargs):
        pytest.fail("clipboard scan attempted file IO")

    before = set(tmp_path.rglob("*"))
    with monkeypatch.context() as io:
        io.setattr(controller, "_job", inline)
        io.setattr(np, "fromfile", no_file)
        io.setattr(cv2, "imwrite", no_file)
        io.setattr(tempfile, "mkstemp", no_file)
        io.setattr(tempfile, "NamedTemporaryFile", no_file)
        controller.scan_clipboard_image(data.tobytes())
    assert set(tmp_path.rglob("*")) == before
    assert full.call_count == detect.call_count == 2
    np.testing.assert_array_equal(detect.call_args.args[0], frame)
    snapshot = controller.session.snapshot()
    assert snapshot["offer"] == expected
    assert snapshot["sources"]["offer"]["source"] == "image"
    assert not snapshot["confirmed_augments"]


@pytest.mark.parametrize("lines, expected", [
    ([_line("尤里卡", 50, 5)], ["1030"]),
    ([_line("珠光护手", 520, 8), _line("尤里卡", 140, 10)], ["1030", "1048"]),
    ([_line("珠光护手", 96, 120), _line("尤里卡", 108, 15), _line("尤里卡", 102, 55)],
     ["1030", "1048"]),
    ([_line("急救用具", 450, 7), _line("尤里卡", 50, 7), _line("巫师式思考", 150, 6),
      _line("珠光护手", 350, 9), _line("尤里卡", 250, 9), _line("炼狱龙魂", 550, 10)],
     ["1030", "1097", "1048", "1037"]),
])
def test_empty_full_slots_allow_crops_and_deduplicate(controller, monkeypatch, lines, expected):
    _recognition(monkeypatch, lines, SimpleNamespace(slots=[None, None, None]))
    assert controller.scan_frame(np.zeros((180, 600, 3), np.uint8)) == expected


def test_file_scan_keeps_full_detector_positions_and_skips_fallback(controller, monkeypatch):
    full, detect = _recognition(monkeypatch, [], SimpleNamespace(slots=[None, "1030", None, None, "1048"]))
    frame = np.zeros((90, 160, 3), np.uint8)
    raw = cv2.imencode(".png", frame)[1]
    read = Mock(return_value=raw)
    monkeypatch.setattr(np, "fromfile", read)
    monkeypatch.setattr(controller, "_job", lambda key, work, done: done(work(), None))
    controller.scan_image("截图.png")
    read.assert_called_once_with("截图.png", dtype=np.uint8)
    np.testing.assert_array_equal(full.call_args.args[0], frame)
    detect.assert_not_called()
    assert controller.session.snapshot()["offer"] == [None, "1030", None, None]


def test_rejected_and_stale_clipboard_results_keep_existing_offer(controller, monkeypatch):
    jobs = []
    monkeypatch.setattr(controller, "_job", lambda key, work, done: jobs.append((work, done)))
    controller.scan_clipboard_image(b"bad image")
    controller.set_offer(["1048"])
    work, done = jobs.pop()
    with pytest.raises(ValueError, match="无法读取"):
        work()
    done(["1030"], None)
    assert controller.session.snapshot()["offer"] == ["1048"]
    full, _ = _recognition(monkeypatch, [_line("完全不相关的文字", 100, 20)])
    with pytest.raises(ValueError, match="图片过大"):
        controller.scan_frame(np.broadcast_to(np.uint8(0), (6001, 4000, 3)))
    full.assert_not_called()
    with pytest.raises(ValueError, match="没有识别到"):
        controller.scan_frame(np.zeros((50, 200, 3), np.uint8))


@pytest.mark.parametrize("change", ["clock", "confirm", "session", "champion", "reroll"])
def test_live_ticks_do_not_discard_screenshots_or_overwrite_new_picks(controller, monkeypatch, change):
    jobs = []
    monkeypatch.setattr(controller, "_job", lambda key, work, done: jobs.append(done))
    s = controller.session
    s.update_live({"phase": "ingame", "champion_id": "1"})
    s.set_offer(["1030"])
    controller.scan_clipboard_image(b"deferred")
    s.update_live({"game_time": 132, "gold": 1040})
    if change == "confirm":
        s.confirm_augment("1030")
    elif change == "session":
        s.reset()
    elif change == "champion":
        s.set_hero("22", preserve_session=True)
    elif change == "reroll":
        s.set_offer(["1030"], reroll=True)
    before = s.snapshot()
    jobs[0](["1097", "1048"], None)
    if change == "clock":
        assert s.snapshot()["offer"] == ["1097", "1048"] and s.snapshot()["gold"] == 1040
    else:
        assert s.snapshot() == before
