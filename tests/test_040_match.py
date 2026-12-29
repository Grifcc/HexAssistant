"""Offscreen comparisons and in-memory clipboard input. No desktop clipboard."""
import os
from unittest.mock import Mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from haidou.champ_select import compare_champ_select
from haidou.controller import Controller
from haidou.ui import MainWindow


@pytest.fixture
def match(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    monkeypatch.setattr("requests.Session.request", lambda *_a, **_kw: pytest.fail("unexpected network"))
    monkeypatch.setattr("haidou.engine.PersonalEngine._prefetch_hero", lambda *_: None)
    c = Controller(tmp_path, offline=True)
    c.timer.stop()
    w = MainWindow(c)
    w.show()
    app.processEvents()
    yield w, c
    w.close()
    w.deleteLater()
    c.close()
    app.processEvents()


def _heroes(table):
    return [table.item(i, 0).data(Qt.UserRole) for i in range(table.rowCount())]


def test_selection_card_pins_current_updates_band_and_collapses(match):
    w, c = match
    table = w.bench_table
    assert w.bench_card.isHidden()
    c.session.update_live({"phase": "champ_select", "bench_champion_ids": ["22", "10"]})
    c.changed.emit()
    assert w.bench_card.isVisible() and w.bench_toggle.isChecked()
    assert table.rowCount() == 2 and w.bench_picker.isHidden()
    c.session.update_live({"champion_id": "1", "bench_champion_ids": ["22", "10", "1"]})
    c.changed.emit()
    assert _heroes(table)[0] == "1"
    assert table.cellWidget(0, 5).text() == "当前英雄"
    assert table.cellWidget(1, 5).text() == "设为当前英雄"
    count = table.refresh_count
    c.changed.emit()
    assert table.refresh_count == count
    w.band_combo.setCurrentIndex(w.band_combo.findData("high"))
    expected = compare_champ_select(c.catalog, c.session.snapshot())
    assert _heroes(table) == [r["id"] for r in expected]
    for i, row in enumerate(expected):
        assert table.item(i, 0).text() == row["name"]
        assert not table.item(i, 0).icon().isNull()
        assert table.item(i, 1).text() == f"{row['win_rate']:.1%}"
        assert table.item(i, 2).text() == f"#{row['rank']}"
        assert table.item(i, 3).text() == row["tier_grade"]
        assert all(a["name"] in table.item(i, 4).text() for a in row["top_augments"])
    table.cellWidget(1, 5).click()
    assert c.session.snapshot()["champion_id"] == w.hero_combo.currentData() == expected[1]["id"]
    assert table.isVisible() and _heroes(table)[0] == expected[1]["id"]
    w.bench_toggle.click()
    c.changed.emit()
    assert w.bench_card.isHidden()
    w.bench_toggle.click()
    assert w.bench_card.isVisible()
    c.session.update_live({"phase": "ingame"})
    c.changed.emit()
    assert w.bench_card.isHidden() and not w.bench_toggle.isChecked()
    c.session.update_live({"phase": "champ_select"})
    c.changed.emit()
    assert w.bench_card.isVisible() and table.rowCount() == 1


def test_offline_comparison_can_switch_back_without_faking_a_client(match):
    w, c = match
    w.bench_toggle.click()
    assert w.bench_card.isVisible() and w.bench_empty.isVisible()
    c.set_hero("1")
    w.bench_picker.setCurrentIndex(w.bench_picker.findData("22"))
    w.bench_add.click()
    assert _heroes(w.bench_table) == ["1", "22"]
    w.bench_table.cellWidget(1, 5).click()
    assert _heroes(w.bench_table) == ["22", "1"]
    assert c.session.snapshot()["phase"] == "idle"
    assert not c.session.snapshot()["bench_champion_ids"]
    w.bench_clear.click()
    assert _heroes(w.bench_table) == ["22"]


def test_paste_limited_to_match_page_outside_editors_and_updates_card_count(match, monkeypatch):
    w, c = match
    image = QImage(360, 90, QImage.Format_RGB32)
    image.fill(Qt.blue)
    clipboard = Mock()
    clipboard.image.return_value = image
    monkeypatch.setattr(QApplication, "clipboard", staticmethod(lambda: clipboard))
    spy = Mock(wraps=c.scan_clipboard_image)
    monkeypatch.setattr(c, "scan_clipboard_image", spy)
    monkeypatch.setattr(c.executor, "submit", lambda work: work())
    results = [["1030", "1097", "1048", "1136"], ["1097", "1030", "1136"]]
    scan = Mock(side_effect=results)
    monkeypatch.setattr(c, "scan_frame", scan)
    c.set_hero("1")
    for editor in (w.hero_combo, w.gold_input, w.cards[0].selector, w.item_picker):
        editor.setFocus()
        assert not w.paste_shortcut.isEnabled()
    w.cards[0].selector.setEditText("未完成的搜索")
    w.paste_button.setFocus()
    assert w.paste_shortcut.isEnabled() and w.paste_shortcut.key().toString() == "Ctrl+V"
    w.paste_shortcut.activated.emit()
    assert spy.call_args.args[0].startswith(b"\x89PNG")
    assert scan.call_args.args[0].shape == (90, 360, 3)
    assert w.card_count.currentData() == 4 and w.cards[3].isVisible()
    assert [card.selector.currentData() for card in w.cards] == results[0]
    w.paste_button.click()
    assert w.card_count.currentData() == 3 and w.cards[3].isHidden()
    assert [card.selector.currentData() for card in w.cards[:3]] == results[1]
    assert not c.session.snapshot()["confirmed_augments"]
    w.navigation.setCurrentRow(3)
    w.navigation.setFocus()
    assert not w.paste_shortcut.isEnabled()
    assert spy.call_count == 2


def test_clipboard_empty_and_24mp_guard_keep_current_offer(match, monkeypatch):
    w, c = match
    c.set_offer(["1030"])
    clipboard = Mock()
    monkeypatch.setattr(QApplication, "clipboard", staticmethod(lambda: clipboard))
    scan = Mock()
    monkeypatch.setattr(c, "scan_clipboard_image", scan)
    clipboard.image.return_value = QImage()
    w.paste_button.click()
    assert "没有图片" in w.toast.text()
    huge = Mock()
    huge.isNull.return_value = False
    huge.width.return_value, huge.height.return_value = 6001, 4000
    clipboard.image.return_value = huge
    w.paste_button.click()
    assert "图片过大" in w.toast.text()
    huge.save.assert_not_called()
    scan.assert_not_called()
    assert c.session.snapshot()["offer"] == ["1030"]
