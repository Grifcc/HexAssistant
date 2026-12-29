"""Synthetic post-game rosters from a single LCU query batch."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QTextDocument
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from haidou.controller import Controller
from haidou.ui import MainWindow


@pytest.fixture
def history(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("ARAMHEX_HOME", str(tmp_path / "recognition"))
    controller = Controller(tmp_path, offline=True)
    controller.timer.stop()
    players = [{"id": f"player-{i}", "name": f"队员{i}#CN1", "team": 200 if i % 2 else 100,
                "win": i % 2 == 0, "champion_id": i + 1, "items": ["1058", "1058", "3006"],
                "augments": ["1030", "1097", "1002"], "kills": i, "deaths": 2, "assists": 9}
               for i in range(10)]
    players[-1]["name"] = "<b>对方</b>#CN1"
    controller.repo.set_matches([{"id": "main", "region": "CN", "participants": players,
                                  "self_player_id": "player-0", "started_at": 1745000000}])
    window = MainWindow(controller)
    window.show()
    window.navigation.setCurrentRow(1)
    app.processEvents()
    yield controller, window, players
    window.close()
    window.deleteLater()
    controller.close()
    controller.executor.shutdown(wait=True, cancel_futures=True)
    controller.repo.close()
    app.processEvents()


def test_interleaved_five_vs_five_uses_grouped_teams_and_local_images(history):
    controller, window, _ = history
    view = window.history_details
    text = view.toPlainText()
    allies, opponents = text.split("敌方队伍 · 失败")
    assert "我方队伍 · 胜利" in allies and "本人" in allies and allies.count("队友") == 4
    assert "队员8#CN1" in allies and "队员1#CN1" in opponents and "<b>对方</b>#CN1" in opponents
    assert opponents.count("对手") == 5 and "9/2/9" in opponents
    assert "安妮" in text and "无用大棒、无用大棒" in text and "尤里卡" in text
    markup = view.toHtml()
    assert all(color in markup for color in ("#caadff", "#c1d6ea", "#f6cf7b"))
    for url in ("hero://1", "item://1058"):
        assert url in markup
        assert not view.document().resource(QTextDocument.ImageResource, QUrl(url)).isNull()
    assert view.horizontalScrollBar().maximum() == 0
    assert controller.repo.get_match("main")["participants"][0]["items"] == ["1058", "1058", "3006"]


def test_player_link_filters_batch_by_exact_identity_and_region_then_releases_on_search(history):
    controller, window, players = history
    additional = [{"id": mid, "region": region, "participants": [{**players[2], "id": pid}]}
                  for mid, region, pid in [("other", "CN", "player-2"), ("foreign", "EU", "player-2"),
                                           ("namesake", "CN", "different-id")]]
    controller.repo.set_matches([controller.repo.get_match("main"), *additional])
    view = window.history_details
    cursor = view.document().find("队员2#CN1")
    assert cursor.charFormat().anchorHref() == "player:player-2"
    cursor.setPosition(cursor.selectionStart() + 1)
    QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=view.cursorRect(cursor).center())
    assert window.history_query.text() == "队员2#CN1"
    table = window.history_table
    assert {table.item(i, 6).text() for i in range(table.rowCount())} == {"main", "other"}
    window.history_query.clear()
    window._refresh_history()
    assert table.rowCount() == 4


def test_missing_identity_and_unknown_teams_do_not_infer_sides(history):
    controller, window, players = history
    controller.repo.set_matches([{"id": "partial", "participants": [
        {**players[0], "team": "0", "isHidden": True}, players[1], players[2]]}])
    window.history_query.setText("partial")
    window._refresh_history()
    text = window.history_details.toPlainText()
    assert "蓝方队伍" in text and "红方队伍" in text and "队伍未知" in text
    assert "本人" not in text and "队友" not in text and "对手" not in text
    assert "player:player-0" not in window.history_details.toHtml()
    assert not window.history_tabs[2].isEnabled()


def test_public_riot_tag_fallback_never_uses_match_local_id(history):
    controller, window, players = history
    controller.repo.set_matches([controller.repo.get_match("main"), {"id": "tagged", "region": "CN",
                                  "participants": [{"name": players[3]["name"]}, {"name": "同名"}]}])
    window.history_query.setText("tagged")
    window._refresh_history()
    doc = window.history_details.document()
    assert not doc.find("同名").charFormat().anchorHref()
    href = doc.find(players[3]["name"]).charFormat().anchorHref()
    assert QUrl(href).path() == players[3]["name"]
    window.history_details.anchorClicked.emit(QUrl(href))
    assert window.history_table.rowCount() == 1
    assert window.history_table.item(0, 6).text() == "main"
