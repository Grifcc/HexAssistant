"""Overlay contract tests, using synthetic records and no game interaction."""
import os
from copy import deepcopy
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QObject, Signal, Qt
from PySide6.QtWidgets import QApplication

from haidou.overlay import DRAW_KEY, GameOverlay
from lolhex.vision import window as win


class FakeController(QObject):
    message = Signal(str)

    def __init__(self):
        super().__init__()
        self.engine = SimpleNamespace(observing=False, icons=None, snapshot=lambda: {"phase": "ingame"})
        self.calls = []
        self.state = {
            "context": {"champion_id": "1", "band": "all", "confirmed_augments": []},
            "heroes": [{"id": "1", "name": "测试英雄"}], "selected": [],
            "equipment": [{"id": str(i), "name": f"测试装备{i}", "source": "rule", "reason": "测试理由"} for i in range(5)],
            "evaluation": {"slots": [{"id": "10", "name": "测试强化"}]},
        }

    def snapshot(self):
        return deepcopy(self.state)

    def confirm_augment(self, aid):
        self.calls.append(("confirm_augment", aid))
        self.state["context"]["confirmed_augments"].append(aid)
        self.state["selected"].append({"id": aid, "name": "测试强化"})


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def overlay(app, monkeypatch):
    controller = FakeController()
    drawn = {}
    monkeypatch.setattr(win, "set_drawn", lambda key, rects: drawn.update({key: rects}))
    result = GameOverlay(controller)
    result.timer.stop()
    yield result, controller, drawn
    result.close()
    app.processEvents()


def test_preview_has_four_items_and_confirm_only_records_context(overlay):
    view, controller, drawn = overlay
    panel = view.preview(win.Rect(0, 0, 1280, 850))
    assert panel.isVisible()
    assert len(panel.equipment) == 4
    assert "测试装备3" in panel.equipment[3].text()
    assert not panel.windowFlags() & Qt.WindowType.WindowTransparentForInput
    assert panel.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
    assert DRAW_KEY not in drawn
    panel.offer_buttons[0].click()
    assert controller.calls == [("confirm_augment", "10")]
    assert panel.offer_buttons[0].text() == "已记录：测试强化"
    assert not panel.offer_buttons[0].isEnabled()


def test_live_collapse_reduces_capture_exclusion_and_close_clears_it(overlay):
    view, controller, drawn = overlay
    panel = view.panel
    panel.update_from(controller.snapshot())
    panel.place(win.Rect(0, 0, 1280, 850))
    before = drawn[DRAW_KEY][0]
    panel.toggle_button.click()
    after = drawn[DRAW_KEY][0]
    assert after.height < before.height
    assert not panel.body.isVisible()
    view.close()
    assert drawn[DRAW_KEY] == []
    assert not view.timer.isActive()


def test_observation_and_foreground_gate_visibility(overlay, monkeypatch):
    view, controller, _ = overlay
    rect = win.Rect(0, 0, 1280, 850)
    view.preview(rect)
    view._tick()
    assert not view.panel.isVisible()
    controller.engine.observing = True
    monkeypatch.setattr(win, "find_game_window", lambda: 88)
    monkeypatch.setattr(win, "find_client_window", lambda: 0)
    monkeypatch.setattr(win, "client_rect", lambda hwnd: rect if hwnd == 88 else None)
    monkeypatch.setattr(win, "is_foreground", lambda hwnd: False)
    view._tick()
    assert not view.panel.isVisible()
    monkeypatch.setattr(win, "is_foreground", lambda hwnd: hwnd == 88)
    view._tick()
    assert view.panel.isVisible()
