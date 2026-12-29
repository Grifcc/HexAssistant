"""The atlas describes mechanics separately from observed public win rates."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from haidou.catalog import Catalog
from haidou.controller import Controller
from haidou.synergy_explorer import atlas_rows, augment_atlas_detail
from haidou.ui import MainWindow


@pytest.fixture
def catalog(tmp_path, monkeypatch):
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    return Catalog(tmp_path)


def test_eureka_links_and_banded_observations(catalog):
    catalog.store.set_band("mid")
    data = augment_atlas_detail(catalog, "1030", "high")
    assert data["id"] == "1030" and data["name"] == "尤里卡" and data["rarity"] == "prismatic"
    assert "法术强度" in data["description"] and "<" not in data["description"]
    links = data["positive_synergies"]
    assert len(links) == len({r["partner_id"] for r in links}) == 17
    assert [r["weight"] for r in links] == sorted((r["weight"] for r in links), reverse=True)
    link = next(r for r in links if r["partner_id"] == "1097")
    assert link["blocked_by"] == ["魔法转物理"] and link["weight"] == .75
    assert link["partner_name"] and link["partner_rarity"] and link["why"]
    assert [(c["partner_id"], c["disables"]) for c in data["conflicts"]] == [("1206", False)]
    assert data["item_rules"][0]["items"] == [catalog.item_name("3089")]
    assert data["item_rules"][0]["kind"] == "scaling"

    observed = next(r for r in catalog.augments(None, "high") if r["id"] == "1030")
    assert data["win_rate"] == observed["win_rate"] and data["games"] == observed["games"]
    heroes, by_hero = catalog.store.dataset.table("high")
    samples = {h: rows["1030"] for h, rows in by_hero.items() if rows.get("1030", {}).get("games", 0) >= 250}

    def smoothed(h):
        row = samples[h]
        return (row["win_rate"] * row["games"] + heroes[h]["win_rate"] * 300) / (row["games"] + 300)

    assert [r["hero_id"] for r in data["best_heroes"]] == sorted(samples, key=smoothed, reverse=True)[:10]
    for row in data["best_heroes"]:
        source = samples[row["hero_id"]]
        assert row["games"] == source["games"] and row["win_rate"] == source["win_rate"]
    assert catalog.store.band == "mid"
    missing = augment_atlas_detail(catalog, "1030", "unavailable")
    assert missing["games"] == 0 and missing["win_rate"] is None and not missing["best_heroes"]


def test_disable_order_and_all_types_of_rules(catalog):
    data = augment_atlas_detail(catalog, "1004")
    assert data["name"] == "回归基本功" and "封印" in data["description"]
    assert {x["partner_id"] for x in data["positive_synergies"]} == {"1098", "3060"}
    assert len(data["conflicts"]) == 12 and all(c["disables"] for c in data["conflicts"])
    disable = next(c for c in data["conflicts"] if c["partner_id"] == "1088")
    reverse = next(c for c in augment_atlas_detail(catalog, "1088")["conflicts"] if c["partner_id"] == "1004")
    assert disable["directed_note"] == reverse["directed_note"] == "先选回归基本功，后选终极刷新会失效"
    assert not data["item_rules"] and len(data["best_heroes"]) == 10
    quest = augment_atlas_detail(catalog, "1156")["item_rules"][0]
    assert quest["kind"] == "quest" and quest["items"] == [catalog.item_name(i) for i in ("3089", "3157")]
    crit = augment_atlas_detail(catalog, "1048")["item_rules"][0]
    assert crit["kind"] == "attribute" and catalog.item_name("3031") in crit["items"]
    rows = atlas_rows(catalog)
    assert sum(r["positive_count"] + r["conflict_count"] for r in rows) == 2 * 769


def test_atlas_navigation_filters_and_hero_drilldown(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    ctrl = Controller(tmp_path, offline=True)
    ctrl.timer.stop()
    win = MainWindow(ctrl)
    try:
        win.show()
        before = ctrl.session.snapshot()
        win.navigation.setCurrentRow(2)
        table, atlas = win.stats_table, win.atlas
        assert atlas.table.rowCount() == 0
        win.stats_kind.setCurrentText("海克斯排行")
        row = next(i for i in range(table.rowCount()) if table.item(i, 0).data(Qt.UserRole) == "1030")
        item = table.item(row, 2)
        table.scrollToItem(item)
        app.processEvents()
        pos = table.visualItemRect(item).center()
        QTest.mouseClick(table.viewport(), Qt.LeftButton, pos=pos)
        QTest.mouseDClick(table.viewport(), Qt.LeftButton, pos=pos)
        app.processEvents()
        assert win.stats_kind.currentText() == "联动图鉴" and atlas.isVisible() and not table.isVisible()
        assert atlas.current_id == "1030"
        assert atlas.table.item(atlas.table.currentRow(), 2).text() == "17 联动 · 1 冲突"
        text = atlas.detail.toPlainText()
        assert all(t in text for t in ("尤里卡", "正向联动牌", "冲突与禁用警示", "关联装备机制", "最佳契合英雄 Top 10"))
        atlas.rarity.setCurrentText("白银")
        atlas.query.setText("1004")
        assert atlas.current_id is None and "暂无匹配结果" in atlas.detail.toPlainText()
        atlas.rarity.setCurrentText("仅含联动规则")
        assert atlas.current_id == "1004" and "封印" in atlas.detail.toPlainText()
        assert 'href="augment:1098"' in atlas.detail.toHtml()
        atlas.detail.anchorClicked.emit(QUrl("augment:1098"))
        assert atlas.current_id == "1098" and not atlas.query.text()
        win.stats_band.setCurrentIndex(win.stats_band.findData("high"))
        ctrl.changed.emit()
        expected = augment_atlas_detail(ctrl.catalog, "1098", "high")
        assert atlas.current_id == "1098" and f'{expected["games"]:,} 局' in atlas.detail.toPlainText()
        hid = expected["best_heroes"][0]["hero_id"]
        assert f'href="hero:{hid}"' in atlas.detail.toHtml()
        atlas.detail.anchorClicked.emit(QUrl(f"hero:{hid}"))
        assert win.stats_kind.currentText() == "英雄排行" and table.isVisible()
        assert table.rowCount() == 1 and table.item(0, 0).data(Qt.UserRole) == hid
        assert ctrl.session.snapshot() == before
    finally:
        win.close()
        win.deleteLater()
        ctrl.close()
        ctrl.executor.shutdown(wait=True, cancel_futures=True)
        ctrl.repo.close()
        app.processEvents()
