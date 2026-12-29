"""Offline interaction tests for the equipment HUD."""
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from haidou import overlay
from haidou.controller import Controller
from lolhex.vision import window as win


@pytest.fixture
def hud(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    monkeypatch.setattr(overlay, "_native_available", lambda: False)
    monkeypatch.setattr(win, "set_drawn", lambda *_: None)
    controller = Controller(tmp_path, offline=True)
    controller.timer.stop()
    panel = overlay.EquipmentPanel(controller)
    panel.update_from(controller.snapshot())
    panel.place(win.Rect(0, 0, 1440, 900))
    app.processEvents()
    yield controller, panel, tmp_path / "preferences.json"
    panel.close()
    controller.close()
    controller.executor.shutdown(wait=True, cancel_futures=True)
    controller.repo.close()
    app.processEvents()


def _drag(panel):
    QTest.mousePress(panel.head, Qt.LeftButton, pos=QPoint(130, 10))
    QTest.mouseMove(panel.head, QPoint(40, 23))


def test_live_anchor_saved_on_release_restored_scaled_and_reset(hud):
    controller, panel, path = hud
    controller.set_auto_options(False, False)
    assert panel.reset_pos_button.isHidden()
    start = panel.pos()
    _drag(panel)
    assert panel.x() < start.x() and panel.reset_pos_button.isVisible()
    assert json.loads(path.read_text("utf-8"))["overlay_anchor"] is None
    QTest.mouseRelease(panel.head, Qt.LeftButton)
    stored = json.loads(path.read_text("utf-8"))
    assert stored["overlay_anchor"] == list(panel._anchor)
    assert not stored["auto_connect"] and not stored["auto_opponents"]

    controller.overlay_anchor = None
    controller._read_preferences()
    restored = overlay.EquipmentPanel(controller)
    try:
        assert restored._anchor == panel._anchor
        restored.update_from(controller.snapshot())
        restored.place(panel._target)
        assert restored.pos() == panel.pos() and restored.reset_pos_button.isVisible()
        larger = win.Rect(-1920, 80, 1920, 1080)
        restored.place(larger)
        assert restored.x() == larger.left + round(larger.width * restored._anchor[0])
        assert restored.y() == larger.top + round(larger.height * restored._anchor[1])
        restored.place(panel._target)
        restored.reset_pos_button.click()
        assert restored.pos() == start and restored.reset_pos_button.isHidden()
        assert restored._anchor is controller.overlay_anchor is None
        assert json.loads(path.read_text("utf-8"))["overlay_anchor"] is None
    finally:
        restored.close()


def test_preview_drag_and_reset_leave_live_anchor_intact(hud):
    controller, panel, path = hud
    controller.set_overlay_anchor((.25, .10))
    before = path.read_bytes()
    panel.place(panel._target, preview=True)
    assert panel._anchor is None
    _drag(panel)
    QTest.mouseRelease(panel.head, Qt.LeftButton)
    assert panel.reset_pos_button.isVisible()
    panel.reset_pos_button.click()
    assert panel._anchor is None and panel.reset_pos_button.isHidden()
    assert path.read_bytes() == before
    panel.place(panel._target)
    assert panel._anchor == (.25, .10) and panel.reset_pos_button.isVisible()


def test_malformed_anchor_does_not_break_other_preferences(hud):
    controller, _, path = hud
    for value in ([.2], [True, .2], [-.1, .3], [1, 2], ["x", .2], "bad"):
        path.write_text(json.dumps({"overlay_anchor": value, "band": "high"}), encoding="utf-8")
        controller._read_preferences()
        assert controller.overlay_anchor is None and controller.session.snapshot()["band"] == "high"


def test_hud_includes_clean_mechanics_on_candidates_picks_and_search(hud, monkeypatch):
    controller, panel, _ = hud
    controller.session.set_hero("1")
    controller.set_offer(["1030", "1097", "1318"])
    snapshot = controller.snapshot()
    monkeypatch.setattr(controller.catalog, "static_augment",
                        lambda aid: {"desc": "获得<b>25%</b>技能急速。"} if aid == "1030" else {})
    panel.update_from(snapshot)
    assert panel.testAttribute(Qt.WA_AlwaysShowToolTips)
    tip = panel.offer_buttons[0].toolTip()
    assert "获得25%技能急速。" in tip and "记录第 1 张" in tip
    panel.add_button.click()
    assert panel.picker.testAttribute(Qt.WA_AlwaysShowToolTips)
    panel.picker.search.setText("1030")
    assert "获得25%技能急速。" in panel.picker.results.item(0).toolTip()
    panel.picker.cancel.click()
    panel.offer_buttons[0].click()
    tip = panel.selected_buttons[0].toolTip()
    assert "获得25%技能急速。" in tip and "撤回记录" in tip
