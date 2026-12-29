"""UI integration contract tests; all records below are synthetic fixtures."""
import os
from copy import deepcopy

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from haidou.ui import MainWindow


class FakeController(QObject):
    changed = Signal()
    message = Signal(str)

    def __init__(self):
        super().__init__()
        self.calls = []
        self.state = {
            "version": "test", "data": {"patch": "test", "seq": 1, "date": "2026-01-01", "source": "synthetic"},
            "context": {"champion_id": "1", "band": "all", "offer": ["10", "20", "30"], "confirmed_augments": [], "items": [], "gold": 0},
            "heroes": [{"id": "1", "name": "测试英雄甲", "title": "甲"}, {"id": "2", "name": "测试英雄乙", "title": "乙"}],
            "augment_choices": [{"id": "10", "name": "测试强化甲"}, {"id": "20", "name": "测试强化乙"}, {"id": "30", "name": "测试强化丙"}],
            "evaluation": {"slots": [{"id": "10", "name": "测试强化甲", "score": 1.2, "win": .5, "games": 1234, "verdict": "测试", "reasons": []}], "advice": "测试建议"},
            "equipment": [{"id": "99", "name": "测试装备", "reason": "测试规则", "source": "rule"}],
            "selected": [], "connection": {}, "busy": False,
        }

    def snapshot(self):
        return deepcopy(self.state)

    def set_hero(self, hid):
        self.calls.append(("set_hero", hid))
        self.state["context"]["champion_id"] = hid
        self.changed.emit()

    def set_band(self, band):
        self.calls.append(("set_band", band))
        self.state["context"]["band"] = band
        self.changed.emit()

    def set_offer(self, ids):
        self.calls.append(("set_offer", ids))
        self.state["context"]["offer"] = ids
        self.changed.emit()

    def confirm_augment(self, aid):
        self.calls.append(("confirm_augment", aid))
        self.state["context"]["confirmed_augments"].append(aid)
        self.state["selected"].append({"id": aid, "name": "已确认测试强化"})
        self.changed.emit()

    def remove_augment(self, aid):
        self.calls.append(("remove_augment", aid))

    def set_items(self, ids):
        self.calls.append(("set_items", ids))
        self.state["context"]["items"] = ids
        self.changed.emit()

    def set_gold(self, value):
        self.calls.append(("set_gold", value))
        self.state["context"]["gold"] = value
        self.changed.emit()

    def history_rows(self, query=""):
        return []

    def premade_rows(self):
        return []

    def stats_rows(self, kind="heroes", query=""):
        self.calls.append(("stats_rows", kind, query))
        return [{"id": "1", "name": "测试英雄甲", "win_rate": .5, "games": 100, "note": "synthetic"}]

    def skill_rows(self, query=""):
        return []


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(app):
    controller = FakeController()
    result = MainWindow(controller)
    yield result, controller
    result.close()
    result.deleteLater()
    app.processEvents()


def test_snapshot_refresh_does_not_repopulate_unchanged_table(window):
    win, ctrl = window
    count = win.equipment_table.refresh_count
    for _ in range(5):
        ctrl.changed.emit()
    assert win.equipment_table.refresh_count == count
    assert win.hero_combo.currentData() == "1"
    assert not win._offers_dirty


def test_unapplied_manual_offer_is_not_replaced_by_poll(window):
    win, ctrl = window
    win.cards[0].selector.setCurrentIndex(win.cards[0].selector.findData("20"))
    assert win._offers_dirty
    ctrl.changed.emit()
    assert win.cards[0].selector.currentData() == "20"
    assert win.cards[0].verdict.text() == "待应用"
    win._apply_offer()
    assert ctrl.state["context"]["offer"] == ["20", "20", "30"]
    assert not win._offers_dirty


def test_confirm_is_explicit_and_disappearing_offer_does_not_confirm(window):
    win, ctrl = window
    ctrl.state["context"]["offer"] = []
    ctrl.changed.emit()
    assert not any(call[0] == "confirm_augment" for call in ctrl.calls)
    ctrl.state["context"]["offer"] = ["10", "20", "30"]
    ctrl.changed.emit()
    win.cards[0].confirm_button.click()
    assert ("confirm_augment", "10") in ctrl.calls
    assert win.cards[0].confirm_button.text() == "已确认"


def test_data_navigation_and_unknown_skill_empty_state(window):
    win, ctrl = window
    win.navigation.setCurrentRow(2)
    assert win.stats_table.rowCount() == 1
    assert any(call[0] == "stats_rows" for call in ctrl.calls)
    win.navigation.setCurrentRow(3)
    assert "不可估计" in win.skill_empty.text()
    assert win.skill_table.rowCount() == 0


def test_editable_unknown_hero_does_not_reuse_previous_id(window):
    win, ctrl = window
    win.hero_combo.setEditText("不存在的英雄")
    win._hero_changed()
    assert not any(call[0] == "set_hero" for call in ctrl.calls)
    assert "选择一个英雄" in win.toast.text()


def test_inventory_apply_captures_gold_before_reentrant_snapshot(window):
    win, ctrl = window
    win.inventory_edit.setText("3006, 3031")
    win.gold_input.setValue(3500)
    win._apply_inventory()
    assert ctrl.state["context"]["items"] == ["3006", "3031"]
    assert ctrl.state["context"]["gold"] == 3500
