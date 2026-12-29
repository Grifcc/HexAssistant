"""UI integration contract tests; all records below are synthetic fixtures."""
import os
from copy import deepcopy

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtWidgets import QApplication, QPushButton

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

    def reset_session(self):
        self.calls.append(("reset_session",))
        self.state["context"]["offer"] = []
        self.changed.emit()

    def start_observation(self):
        self.calls.append(("start_observation",))
        self.state["observing"] = True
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

    def stats_rows(self, kind="heroes", query="", band=None, hero_id=None):
        self.calls.append(("stats_rows", kind, query))
        return [{"id": "1", "name": "测试英雄甲", "win_rate": .5, "games": 100, "note": "synthetic"}]

    def connect_client(self, path):
        self.calls.append(("connect_client", path))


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


def test_valid_selection_applies_immediately_and_explicit_refresh_still_works(window):
    win, ctrl = window
    win.cards[0].selector.setCurrentIndex(win.cards[0].selector.findData("20"))
    assert not win._offers_dirty
    assert ctrl.calls.count(("set_offer", ["20", "20", "30"])) == 1
    ctrl.changed.emit()
    assert win.cards[0].selector.currentData() == "20"
    assert win.cards[0].verdict.text() != "待应用"
    win.apply_offer_button.click()
    assert ctrl.calls.count(("set_offer", ["20", "20", "30"])) == 2
    assert ctrl.state["context"]["offer"] == ["20", "20", "30"]
    assert not win._offers_dirty


@pytest.mark.parametrize("action", ["reset", "hero", "start", "toggle"])
def test_manual_edit_releases_ocr_on_context_change(window, action):
    win, ctrl = window
    selector = win.cards[0].selector
    selector.setEditText("未完成的输入")
    assert win._offers_dirty
    if action == "reset":
        next(b for b in win.findChildren(QPushButton) if b.text() == "新的一局").click()
        assert ("reset_session",) in ctrl.calls
        assert selector.currentData() == ""
    elif action == "hero":
        win.hero_combo.setCurrentIndex(win.hero_combo.findData("2"))
        win._hero_changed()
        assert ("set_hero", "2") in ctrl.calls
    else:
        (win.start_button if action == "start" else win.overlay_switch).click()
        assert ("start_observation",) in ctrl.calls
    assert not win._offers_dirty
    # The underlying index and previous snapshot can both be unchanged.
    assert selector.currentText() == selector.itemText(selector.currentIndex())
    ctrl.state["context"]["offer"] = ["30", "20", "10"]
    ctrl.changed.emit()
    assert selector.currentData() == "30"


def test_rule_notice_source_tooltip_and_win_rate_sort(window):
    win, ctrl = window
    assert win.rule_notice.isHidden()
    coverage = {"enabled": False, "note": "版本未匹配，已停用机制规则，仅使用基础统计。"}
    ctrl.state["evaluation"]["rule_coverage"] = coverage
    source = "单件装备统计（全体分段） + 三件套统计"
    ctrl.state["equipment"][0].update(source=source, reason="短列也可能截断建议")
    ctrl.changed.emit()
    assert not win.rule_notice.isHidden() and win.rule_notice.text() == coverage["note"]
    table = win.equipment_table
    assert table.item(0, 5).text() == "核心路线" and table.item(0, 5).toolTip() == source
    assert table.item(0, 6).toolTip() == "短列也可能截断建议"
    assert not table.item(0, 1).toolTip()
    assert win._source_label("机制规则 · 装备属性 + 机制规则 · 已选海克斯") == "机制联动"
    assert win._source_label("三件套统计 + 机制规则 · 装备属性") == "属性契合"
    assert win._source_label("命运之武器资料建议（非统计） · 全体") == "命运参考"
    assert win._source_label("鞋类持有统计（全体分段）") == "鞋类统计"
    coverage["enabled"] = True
    ctrl.changed.emit()
    assert win.rule_notice.isHidden()
    header = win.stats_table.horizontalHeader()
    assert header.sortIndicatorSection() == 2
    assert header.sortIndicatorOrder() == Qt.SortOrder.DescendingOrder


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


def test_data_and_settings_navigation(window):
    win, ctrl = window
    assert win.navigation.count() == win.pages.count() == 4
    win.navigation.setCurrentRow(2)
    assert win.stats_table.rowCount() == 1
    assert any(call[0] == "stats_rows" for call in ctrl.calls)
    win.navigation.setCurrentRow(3)
    assert win.page_title.text() == "连接与设置"
    assert win.pages.currentWidget().isAncestorOf(win.connect_button)


def test_account_button_connects_only_when_available(window):
    win, ctrl = window
    assert win.account_button.text() == "连接客户端"
    win.account_button.click()
    assert win.navigation.currentRow() == 0
    assert ctrl.calls.count(("connect_client", "")) == 1
    ctrl.state["connecting"] = True
    ctrl.changed.emit()
    assert win.account_button.text() == "正在连接…" and not win.account_button.isEnabled()
    ctrl.state.update(connecting=False, offline=True)
    ctrl.changed.emit()
    assert win.account_button.text() == "连接客户端" and not win.account_button.isEnabled()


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
