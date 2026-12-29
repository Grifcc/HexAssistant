"""Ranking filters against the bundled sample, independent of the live session."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from haidou.controller import Controller
from haidou.ui import MainWindow


@pytest.fixture
def rankings(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    monkeypatch.setattr("haidou.engine.PersonalEngine._prefetch_hero", lambda *args: None)
    ctrl = Controller(tmp_path, offline=True)
    ctrl.timer.stop()
    ctrl.set_band("high")
    ctrl.set_hero("1")
    win = MainWindow(ctrl)
    win.navigation.setCurrentRow(2)
    yield ctrl, win
    win.close()
    win.deleteLater()
    ctrl.close()
    ctrl.repo.close()
    app.processEvents()


def assert_ranking(table, expected):
    # Check the actual population and numeric order, not just the active filter names.
    rows = [table.item(i, 0).data(Qt.UserRole + 1) for i in range(table.rowCount())]
    assert rows
    assert {r["id"]: r["games"] for r in rows} == {r["id"]: r["games"] for r in expected}
    rates = [r["win_rate"] for r in rows]
    assert rates == sorted(rates, reverse=True)


def test_hero_and_augment_rankings_can_be_browsed_without_changing_session(rankings):
    ctrl, win = rankings
    table = win.stats_table
    before = ctrl.session.snapshot()
    assert win.stats_band.currentData() == "high"
    assert win.stats_hero.currentText() == "全英雄总榜" and not win.stats_hero.isEnabled()
    assert win.stats_hero.count() == len(ctrl.catalog.heroes()) + 1
    assert not table.item(0, 0).icon().isNull()
    win.stats_band.setCurrentIndex(win.stats_band.findData("casual"))
    assert_ranking(table, ctrl.catalog.heroes("casual"))
    win.stats_kind.setCurrentIndex(win.stats_kind.findData("augments"))
    assert win.stats_hero.isEnabled() and win.stats_hero.isEditable()
    assert_ranking(table, ctrl.catalog.augments(None, "casual"))
    assert not table.isColumnHidden(4)
    assert {(table.item(i, 4).text(), table.item(i, 4).foreground().color().name())
            for i in range(table.rowCount())} == {
        ("白银", "#c1d6ea"), ("黄金", "#f6cf7b"), ("棱彩", "#caadff"),
    }
    win.stats_hero.setCurrentIndex(win.stats_hero.findData("22"))
    ctrl.changed.emit()
    assert_ranking(table, ctrl.catalog.augments("22", "casual"))
    win.stats_hero.setCurrentIndex(0)
    assert_ranking(table, ctrl.catalog.augments(None, "casual"))
    assert ctrl.session.snapshot() == before
    assert win.hero_combo.currentData() == "1" and win.band_combo.currentData() == "high"
    assert ctrl.catalog.store.ranks["band"] == "high"


def test_equipment_ranking_uses_all_bands_and_defaults_to_a_valid_hero(rankings):
    ctrl, win = rankings
    table = win.stats_table
    win.stats_band.setCurrentIndex(win.stats_band.findData("mid"))
    win.stats_kind.setCurrentIndex(win.stats_kind.findData("items"))
    assert not win.stats_band.isEnabled() and win.stats_band.currentData() == "all"
    assert win.stats_hero.currentData() == "1" and not table.item(0, 0).icon().isNull()
    assert_ranking(table, ctrl.catalog.equipment("1"))
    win.stats_hero.setEditText("22")
    win.stats_hero.lineEdit().editingFinished.emit()
    assert_ranking(table, ctrl.catalog.equipment("22"))
    win.stats_hero.setCurrentIndex(0)
    assert win.stats_hero.currentData() == "1"
    win.stats_kind.setCurrentIndex(win.stats_kind.findData("augments"))
    assert win.stats_band.isEnabled() and win.stats_band.currentData() == "mid"
    assert_ranking(table, ctrl.catalog.augments("1", "mid"))
    ctrl.session.reset(keep_hero=False)
    ctrl.changed.emit()
    win.stats_hero.setCurrentIndex(0)
    win.stats_kind.setCurrentIndex(win.stats_kind.findData("items"))
    assert win.stats_hero.currentIndex() == 1
    assert_ranking(table, ctrl.catalog.equipment(win.stats_hero.currentData()))
    assert not ctrl.session.snapshot()["champion_id"]
