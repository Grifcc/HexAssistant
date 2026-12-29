"""Exercise the real match page against the offline catalog and session."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QSignalBlocker, QSize, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from haidou.controller import Controller
from haidou.ui import MainWindow


@pytest.fixture
def match(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    controller = Controller(tmp_path, offline=True)
    controller.timer.stop()
    controller.session.set_hero("1")
    window = MainWindow(controller)
    window.show()
    app.processEvents()
    yield window, controller
    window.close()
    window.deleteLater()
    controller.close()
    controller.repo.close()
    app.processEvents()


def test_dropdown_enter_and_clear_evaluate_without_confirming(match):
    win, ctrl = match
    first, second, _, fourth = win.cards
    first.selector.setCurrentIndex(first.selector.findData("1097"))
    assert ctrl.session.snapshot()["offer"] == ["1097", None, None]
    assert first.score.text() != "—" and first.grade.isVisible()
    assert ctrl.catalog.static_augment("1097")["desc"] in first.toolTip()
    assert first.toolTip() == first.selector.toolTip()
    # Exercise Return alone, without preceding index/activation signals.
    with QSignalBlocker(second.selector):
        second.selector.setEditText(ctrl.catalog.augment_name("1136"))
    QTest.keyClick(second.selector.lineEdit(), Qt.Key_Return)
    assert ctrl.session.snapshot()["offer"] == ["1097", "1136", None]
    assert second.grade.isVisible() and second.score.text() != "—"
    win.card_count.setCurrentIndex(1)
    fourth.selector.setCurrentIndex(fourth.selector.findData("1044"))
    assert ctrl.session.snapshot()["offer"] == ["1097", "1136", None, "1044"]
    assert not ctrl.session.snapshot()["confirmed_augments"]
    fourth.confirm_button.click()
    # A recent group survives OCR disappearance, but never an explicit clear.
    ctrl.session.set_offer([], source="ocr")
    ctrl.changed.emit()
    assert first.selector.currentData() == "1097" and ctrl.session.snapshot()["last_offer"]
    win.clear_offer_button.click()
    snapshot = ctrl.snapshot()
    assert snapshot["context"]["confirmed_augments"] == ["1044"]
    assert not snapshot["context"]["offer"] and not snapshot["context"]["last_offer"]
    assert not snapshot["evaluation"]["slots"]
    assert all(not card.selector.currentData() and card.score.text() == "—" for card in win.cards)


def test_only_partial_slot_is_uncommitted_across_poll_and_other_selection(match):
    win, ctrl = match
    ctrl.set_offer(["1097", "1136", "1044"])
    a, b, c, _ = win.cards
    before = b.score.text(), c.score.text()
    a.selector.setEditText("巫师式")
    ctrl.changed.emit()
    assert a.selector.currentText() == "巫师式" and win._offers_dirty
    assert not a.confirm_button.isEnabled() and not a.grade.isVisible()
    assert b.grade.isVisible() and c.grade.isVisible() and before == (b.score.text(), c.score.text())
    b.selector.setCurrentIndex(b.selector.findData("3081"))
    assert a.selector.currentText() == "巫师式" and b.grade.isVisible()
    assert ctrl.session.snapshot()["offer"] == [None, "3081", "1044"]
    a.selector.setEditText("1097")
    assert not win._offers_dirty and a.grade.isVisible()
    assert ctrl.session.snapshot()["offer"] == ["1097", "3081", "1044"]
    a.selector.setEditText("未完成")
    win.clear_offer_button.click()
    ctrl.changed.emit()
    assert not win._offers_dirty and a.selector.currentText() == a.selector.itemText(0)


def test_item_picker_and_duplicate_inventory_slots(match):
    win, ctrl = match
    slots = win.inventory_slots
    assert len(slots) == 6 and all(s.text() == "+" and s.size() == QSize(40, 40) for s in slots)
    assert win.inventory_edit.isHidden()
    picker = win.item_picker
    slots[0].click()
    assert picker.view().isVisible() and not ctrl.session.snapshot()["items"]
    picker.hidePopup()
    assert "无用大棒" in picker.itemText(picker.findData("1058"))
    for text in ("无用大棒", "1058", "3006"):
        picker.setEditText(text)
        win.add_item_button.click()
    assert ctrl.session.snapshot()["items"] == ["1058", "1058", "3006"]
    assert win.inventory_edit.text() == "1058, 1058, 3006"
    assert not slots[0].icon().isNull()
    assert all(t in slots[0].toolTip() for t in ("无用大棒", "1200", "点击移除此装备"))
    slots[0].click()
    assert ctrl.session.snapshot()["items"] == ["1058", "3006"]
    assert "无用大棒" in slots[0].toolTip() and "狂战士胫甲" in slots[1].toolTip()
    picker.setCurrentIndex(picker.findData("1036"))
    for _ in range(5):
        win.add_item_button.click()
    assert not win.add_item_button.isEnabled()
    assert ctrl.session.snapshot()["items"] == ["1058", "3006"] + ["1036"] * 4
    win.gold_input.setValue(1777)
    win.gold_input.editingFinished.emit()
    win.clear_items_button.click()
    assert not ctrl.session.snapshot()["items"] and ctrl.session.snapshot()["gold"] == 1777
    assert win.add_item_button.isEnabled() and not win.inventory_edit.text()
    assert all(s.text() == "+" and s.icon().isNull() for s in slots)


def test_gold_focus_without_edit_cannot_revert_live_balance(match):
    win, ctrl = match
    ctrl.set_gold(1200)
    win.gold_input.setFocus()
    ctrl.set_gold(1600)
    win.hero_combo.setFocus()
    assert win.gold_input.value() == ctrl.session.snapshot()["gold"] == 1600
    win.gold_input.setFocus()
    win.gold_input.selectAll()
    QTest.keyClicks(win.gold_input, "2150")
    QTest.keyClick(win.gold_input, Qt.Key_Return)
    assert ctrl.session.snapshot()["gold"] == 2150


def test_rarity_chips_mechanics_and_equipment_evidence(match, monkeypatch):
    win, ctrl = match
    for aid in ("1097", "1002", "1030"):
        ctrl.confirm_augment(aid)
    ctrl.add_extra_augment("1136")
    original = ctrl.catalog.static_augment
    monkeypatch.setattr(ctrl.catalog, "static_augment", lambda aid: (
        {"description": "<b>法强</b><br/>转换 &amp; 加速"} if aid == "1030" else original(aid)))
    ctrl.set_gold(1200)
    chips = [win.selected_layout.itemAt(i).widget() for i in range(4)]
    for chip, color in zip(chips, ("#c1d6ea", "#f6cf7b", "#caadff", "#d3bcff")):
        assert color in chip.styleSheet()
    assert chips[-1].text().startswith("＋")
    assert "法强\n转换 & 加速" in chips[2].toolTip()
    assert win.hero_portrait.size() == QSize(32, 32) and not win.hero_portrait.pixmap().isNull()
    table = win.equipment_table
    assert table.rowCount() and table.horizontalHeader().stretchLastSection()
    for i, row in enumerate(ctrl.snapshot()["equipment"]):
        assert not table.item(i, 0).icon().isNull()
        assert table.item(i, 5).toolTip() == row["source"]
        assert len(table.item(i, 5).text()) <= 4
        assert table.item(i, 6).toolTip() == row["reason"]
        assert table.item(i, 6).text() == row["reason_summary"]
        assert row["cost_text"] not in table.item(i, 6).text()
    chips[3].click()
    assert ctrl.session.snapshot()["confirmed_augments"] == ["1097", "1002", "1030"]
