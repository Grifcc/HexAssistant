"""Interactive HUD regression tests. Synthetic data only, no client or game input."""
from copy import deepcopy
import os
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QObject, QPoint, QRect, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from haidou import overlay
from lolhex.vision import window as win


class FixtureController(QObject):
    history_cleared = Signal()

    def __init__(self):
        super().__init__()
        self.calls = []
        self.engine = SimpleNamespace(observing=False, icons=None, snapshot=lambda: {"phase": "ingame"})
        self.data = {
            "context": {"session_id": "one", "champion_id": "1", "gold": 1400},
            "heroes": [{"id": "1", "name": "安妮", "title": "黑暗之女"}],
            "selected": [],
            "augment_choices": [
                {"id": "1030", "name": "尤里卡", "rarity": "prismatic"},
                {"id": "1318", "name": "升级：中娅", "rarity": "silver"},
                {"id": "1002", "name": "尖端发明家", "rarity": "gold"},
            ],
            "equipment": [{"id": "3118", "name": "残疫", "short_reason": "核心路线", "gold_gap": 1300,
                           "component_hint": "开局可买 遗失的章节 · 1200 金", "games": 3000, "win_rate": .505}],
            "evaluation": {"slots": []},
        }

    def snapshot(self):
        return deepcopy(self.data)

    def confirm_augment(self, aid):
        self.calls.append(("add", aid))
        self.data["selected"].append(next(row for row in self.data["augment_choices"] if row["id"] == aid))
        self.data["equipment"][0]["name"] = "中娅沙漏"

    def remove_augment(self, aid):
        self.calls.append(("undo", aid))
        self.data["selected"] = [row for row in self.data["selected"] if row["id"] != aid]
        self.data["equipment"][0]["name"] = "残疫"

    def query_opponent(self, key):
        self.calls.append(("opponent", key))

    def opponent_matches(self, key):
        assert key == "other"
        return [{"win": False, "champion": "安妮", "kda": "2/5/4"},
                {"win": None, "champion": "李青", "kda": "1/0/2"}]

    def set_hero(self, key):
        self.calls.append(("hero", key))
        self.data["context"]["champion_id"] = key


@pytest.fixture
def hud(monkeypatch):
    app = QApplication.instance() or QApplication([])
    drawn = {}
    monkeypatch.setattr(overlay, "_native_available", lambda: False)
    monkeypatch.setattr(win, "set_drawn", lambda key, rects: drawn.update({key: rects}))
    monkeypatch.setattr(win, "give_focus", lambda *args: pytest.fail("preview must not activate other apps"))
    controller = FixtureController()
    view = overlay.GameOverlay(controller)
    panel = view.preview(win.Rect(0, 0, 1440, 900))
    app.processEvents()
    yield app, view, panel, controller, drawn
    view.close()
    app.processEvents()


def test_manual_picker_filters_without_candidates_and_refreshes_gear(hud):
    app, _, panel, controller, _ = hud
    assert not panel.offer_heading.isVisible()
    assert panel.rows[0].icon.pixmap() and not panel.rows[0].icon.pixmap().isNull()
    assert "1,300" in panel.rows[0].cost.text() and "遗失的章节" in panel.component.text()
    panel.add_button.click()
    app.processEvents()
    picker = panel.picker
    assert picker.isVisible() and picker.results.count() == 3
    assert not picker.windowFlags() & Qt.WindowDoesNotAcceptFocus
    picker.rarity_buttons["gold"].click()
    assert picker.results.count() == 1 and "尖端" in picker.results.item(0).text()
    picker.search.setText("中娅")
    assert picker.results.count() == 0
    picker.rarity_buttons[""].click()
    assert picker.results.count() == 1 and picker.results.currentRow() == 0
    QTest.keyClick(picker.search, Qt.Key_Return)
    app.processEvents()
    assert controller.calls == [("add", "1318")]
    assert not picker.isVisible() and panel.isVisible()
    assert panel.equipment[0].text() == "中娅沙漏"
    assert "中娅" in panel.selected_buttons[0].text()
    panel.add_button.click()
    picker.search.setText("1318")
    assert not picker.results.item(0).flags() & Qt.ItemIsEnabled
    QTest.keyClick(picker.search, Qt.Key_Return)
    QTest.keyClick(picker.search, Qt.Key_Escape)
    assert not picker.isVisible() and panel.body.isVisible()
    panel.selected_buttons[0].click()
    assert controller.calls == [("add", "1318"), ("undo", "1318")]
    assert panel.equipment[0].text() == "残疫"


def test_quick_record_remains_after_cards_vanish_until_chosen_or_new_session(hud):
    _, _, panel, controller, _ = hud
    controller.data["evaluation"]["slots"] = [None] + controller.data["augment_choices"]
    panel.update_from(controller.snapshot())
    controller.data["evaluation"]["slots"] = []
    panel.update_from(controller.snapshot())
    assert "最近" in panel.offer_heading.text() and "四选一" in panel.offer_heading.text()
    assert panel.offer_buttons[0].isVisible() and not panel.offer_buttons[0].isEnabled()
    assert panel.offer_buttons[3].isVisible()
    panel.offer_buttons[0].click()
    assert not controller.calls
    panel.offer_buttons[1].click()
    assert controller.calls == [("add", "1030")]
    assert not panel.offer_heading.isVisible()
    panel.selected_buttons[0].click()
    assert panel.offer_buttons[1].isVisible()
    controller.data["context"]["session_id"] = "two"
    panel.offer_buttons[1].click()
    assert controller.calls == [("add", "1030"), ("undo", "1030")]
    assert not panel.offer_heading.isVisible()
    assert panel.offer_buttons[0].property("augmentId") == ""


def test_picker_cannot_commit_into_a_new_session(hud):
    _, _, panel, controller, _ = hud
    panel.add_button.click()
    panel.picker.search.setText("尤里")
    controller.data["context"]["session_id"] = "two"
    QTest.keyClick(panel.picker.search, Qt.Key_Return)
    assert not panel.picker.isVisible()
    assert not controller.calls


def test_opponents_hide_unavailable_statistics_and_query_only_the_clicked_player(hud):
    app, _, panel, controller, _ = hud
    panel.opponent_tab.click()
    assert "等待客户端公开" in panel.opponent_help.text()
    controller.data["opponents"] = [
        {"champion": "安妮", "queryable": False},
        {"name": "测试", "key": "public", "queryable": True, "games": 0, "kda": 0, "win_rate": 0},
        {"name": "其他", "key": "other", "queryable": True, "games": 5,
         "wins": 2, "losses": 3, "win_rate": .4, "kda": 3.1, "status": "已同步"},
    ]
    panel.update_from(controller.snapshot())
    app.processEvents()
    hidden, empty, known = panel.opponent_rows
    assert not hidden.query.isEnabled() and "未公开" in hidden.detail.text()
    assert "KDA" not in empty.detail.text() and "%" not in empty.detail.text()
    assert "40.0%" in known.detail.text() and "3.1" in known.detail.text()
    assert known.status.text() == "已同步"
    known.expand.click()
    assert "2/5/4" in known.history.text() and "—   李青" in known.history.text()
    for state in ("排队中", "查询中", "查询失败"):
        controller.data["opponents"][2].update(status=state, queryable=state == "查询失败", games=None)
        panel.update_from(controller.snapshot())
        assert known.detail.text() == state and not known.history.text()
        assert known.query.isEnabled() == (state == "查询失败")
    controller.data["opponents"][2].update(key="new")
    panel.update_from(controller.snapshot())
    assert not known.history.isVisible()
    hidden.query.click()
    empty.query.click()
    assert controller.calls == [("opponent", "public")]
    assert panel.opponents.isVisible() and panel.add_button.isVisible()


def test_hidden_panel_immediately_drops_opponent_labels_tooltips_and_snapshot(hud):
    _, view, panel, controller, _ = hud
    panel.opponent_tab.click()
    controller.data["opponents"] = [
        {"name": "其他#TAG", "key": "other", "queryable": True, "games": 2, "status": "已同步"}]
    panel.update_from(controller.snapshot())
    row = panel.opponent_rows[0]
    row.expand.click()
    assert row.history.text() and "其他#TAG" in row.title.toolTip()
    view._hide()
    controller.history_cleared.emit()
    assert not row.key and not panel._signature and not panel._snapshot.get("opponents")
    for label in (row.title, row.detail, row.status, row.history):
        assert not label.text() and not label.toolTip()


def test_picker_disappears_with_overlay_and_height_fits_scaled_window(hud, monkeypatch):
    app, view, panel, controller, drawn = hud
    controller.data["equipment"] *= 4
    controller.data["selected"] = controller.data["augment_choices"]
    controller.data["evaluation"]["slots"] = controller.data["augment_choices"]
    monkeypatch.setattr(panel, "devicePixelRatioF", lambda: 1.75)
    rect = QRect(-1720, 54, round(1024 / 1.75), round(600 / 1.75))
    panel.update_from(controller.snapshot())
    panel.place(rect, preview=True)
    app.processEvents()
    assert panel.scroll.verticalScrollBar().maximum() > 0
    for opening in (False, True):
        if opening:
            panel.add_button.click()
        app.processEvents()
        area = (panel.picker if opening else panel).geometry()
        assert rect.contains(area)
        assert 0 < rect.right() - area.right() < 20
        assert overlay.DRAW_KEY not in drawn
    view._hide()
    assert not panel.picker.isVisible() and overlay.DRAW_KEY not in drawn


def test_hero_selection_from_no_hero(hud):
    _, _, panel, controller, _ = hud
    controller.data["context"]["champion_id"] = None
    controller.data["equipment"] = []
    panel.update_from(controller.snapshot())
    panel.choose_hero.click()
    assert not panel.picker.filters.isVisible()
    panel.picker.search.setText("黑暗之女")
    QTest.keyClick(panel.picker.search, Qt.Key_Return)
    assert controller.calls == [("hero", "1")] and panel.hero.text() == "安妮"


def test_preview_closes_and_picker_responds_to_mouse(hud):
    app, view, panel, controller, drawn = hud
    live = [win.Rect(50, 40, 270, 520)]
    drawn[overlay.DRAW_KEY] = live
    panel.add_button.click()
    app.processEvents()
    results = panel.picker.results
    point = results.visualItemRect(results.item(1)).center()
    QTest.mouseClick(results.viewport(), Qt.LeftButton, pos=point)
    app.processEvents()
    assert controller.calls == [("add", "1318")]
    panel.close_preview.click()
    view.close()
    assert not panel.isVisible() and drawn[overlay.DRAW_KEY] is live


def test_drag_position_survives_periodic_layout_and_picker_close(hud):
    app, _, panel, _, drawn = hud
    before = panel.x()
    QTest.mousePress(panel.head, Qt.LeftButton, pos=QPoint(130, 12))
    QTest.mouseMove(panel.head, QPoint(50, 12))
    QTest.mouseRelease(panel.head, Qt.LeftButton)
    app.processEvents()
    panel.place(win.Rect(0, 0, 1440, 900), preview=True)
    moved = panel.x()
    assert moved < before
    panel.add_button.click()
    panel.picker.close()
    app.processEvents()
    assert panel.body.isVisible() and panel.x() == moved
    assert overlay.DRAW_KEY not in drawn


def test_picker_is_the_only_keyboard_window_and_never_steals_focus_on_alt_tab(hud, monkeypatch):
    app, view, panel, controller, _ = hud
    view._hide()
    foreground = [77]
    focus = []
    def activate(hwnd):
        focus.append(hwnd)
        foreground[0] = hwnd
    monkeypatch.setattr(win, "is_foreground", lambda hwnd: hwnd == foreground[0])
    monkeypatch.setattr(win, "foreground_window", lambda: foreground[0])
    monkeypatch.setattr(win, "give_focus", activate)
    monkeypatch.setattr(win, "find_game_window", lambda: 77)
    monkeypatch.setattr(win, "client_rect", lambda hwnd: win.Rect(0, 0, 1440, 900) if hwnd else None)
    for name in ("add_companion", "set_no_activate", "set_window_rect", "window_rect"):
        monkeypatch.setattr(win, name, lambda *_: None)
    monkeypatch.setattr(overlay, "_native_available", lambda: True)
    controller.engine.observing = True
    view._tick()
    assert not panel.close_preview.isVisible()
    panel.add_button.click()
    view._tick()
    assert panel.picker.isVisible() and focus == [int(panel.picker.winId())]
    panel.picker.cancel.click()
    app.processEvents()
    assert focus[-1] == 77 and panel.isVisible()
    panel.add_button.click()
    foreground[0] = 1234
    view._tick()
    assert not panel.picker.isVisible() and not panel.isVisible()
    assert foreground[0] == 1234 and focus.count(77) == 1
